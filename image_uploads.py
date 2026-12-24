"""Validated uploads, atomic content/metadata writes, and reference-aware file cleanup."""
import io
import logging
import re
import threading
import uuid
from contextlib import closing, contextmanager
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError
from pillow_heif import register_heif_opener
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from fastapi.responses import FileResponse, Response, JSONResponse
from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException
from starlette.formparsers import MultiPartException
from auth_security import safe_external_url
from image_limits import MAX_FILE_BYTES, MAX_PIXELS, MAX_EDGE, FORM_BYTES, BODY_LIMIT_MESSAGE

FORMATS = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP",
           ".heic": "HEIF", ".heif": "HEIF"}
MIME_TYPES = {"JPEG": {"image/jpeg", "image/jpg"}, "PNG": {"image/png"}, "WEBP": {"image/webp"},
              "HEIF": {"image/heic", "image/heif", "image/heic-sequence", "image/heif-sequence"}}
# GIF is inspected only to return a precise rejection, never accepted for storage.
INSPECT_FORMATS = [*MIME_TYPES, "GIF"]
# Keep libheif/Pillow security limits. Ignore depth/auxiliary images and decode serially.
register_heif_opener(decode_threads=1, depth_images=False, aux_images=False)
KINDS = {"places": "place_id", "issues": "issue_id"}
FILE_PATH = re.compile(r"(?:places|issues|ads|best|talk)/[0-9a-f]{32}\.webp\Z")
PROCESS_SLOTS = threading.BoundedSemaphore(1)
logger = logging.getLogger(__name__)


def marker_thumbnail_url(place):
    """Only resize registered local photos; never fetch remote URLs on the server."""
    candidates = [place.get('image_url')]
    candidates.extend(image.get('url') for image in place.get('images', []))
    candidates.extend(image.get('url') for image in place.get('merged_images', []))
    for url in candidates:
        if re.fullmatch(r'/uploads/places/[0-9a-f]{32}\.webp', url or ''):
            return url + '?variant=marker'
    return ''


@lru_cache(maxsize=512)
def _marker_thumbnail(path, modified_ns, size):
    # Bounded, in-memory derivatives only. Authorization is checked on EVERY
    # request before this cache, including after an owner hides/deletes a place.
    with PROCESS_SLOTS, Image.open(path) as source:
        with ImageOps.fit(source.convert('RGB'), (160, 160), method=Image.Resampling.LANCZOS) as thumb:
            output = io.BytesIO()
            thumb.save(output, 'WEBP', quality=78, method=4)
            return output.getvalue()


class ImageError(ValueError):
    pass


def upload_error(filename, error):
    # Show a bounded basename to its uploader; never log the original filename.
    name = re.sub(r'[\x00-\x1f\x7f]', '', str(filename or '').replace('\\', '/').rsplit('/', 1)[-1])[:120]
    return ImageError(f'“{name or "선택한 파일"}” — {error}')


async def image_preview(form):
    photo = form.get('image_0')
    if not isinstance(photo, UploadFile) or not photo.filename:
        return JSONResponse({'detail':'이미지를 선택해주세요.'}, status_code=400)
    try:
        pixels, _, _ = await run_in_threadpool(optimize_upload, photo.file, photo.filename, photo.content_type or '')
    except ImageError as error:
        return JSONResponse({'detail':str(upload_error(photo.filename, error))}, status_code=400)
    finally:
        await photo.close()
    # Transient preview only: no file or metadata is persisted before submission.
    return Response(pixels, media_type='image/webp', headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})


class ClosedFormRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()
        async def handle(request):
            try:
                return await handler(request)
            except MultiPartException as exc:
                if exc.message == BODY_LIMIT_MESSAGE:
                    return Response(BODY_LIMIT_MESSAGE, status_code=413)
                raise
            except HTTPException as exc:
                if exc.status_code == 400 and exc.detail == BODY_LIMIT_MESSAGE:
                    return Response(BODY_LIMIT_MESSAGE, status_code=413)
                raise
            finally:
                await request.close()
        return handle


def optimize_image(raw, filename, content_type):
    with PROCESS_SLOTS:
        return _optimize_image(raw, filename, content_type)


def optimize_upload(stream, filename, content_type):
    # Acquire before reading: concurrent requests do not hold multiple original files in RAM.
    with PROCESS_SLOTS:
        return _optimize_image(stream.read(MAX_FILE_BYTES + 1), filename, content_type)


def _optimize_image(raw, filename, content_type):
    expected = None
    dimensions = None
    frames = None
    selected_frame = None
    # Keep arbitrary filenames out of server logs; full picker metadata is available
    # only in the browser's opt-in photo_debug console (never sent as extra telemetry).
    suffix = Path(filename or "").suffix.lower()
    suffix = suffix if suffix in FORMATS or suffix in {".mpo", ".gif"} else "other"
    mime = re.sub(r"[^a-zA-Z0-9.+_/-]", "", (content_type or "")[:80])
    try:
        # Mobile pickers can transcode HEIC to JPEG without updating name/MIME.
        # Decode only our format allowlist; names and MIME are hints, never proof.
        if content_type and not (content_type.lower().startswith("image/") or content_type.lower() == "application/octet-stream"):
            raise ImageError("지원하지 않는 이미지 형식입니다. JPG, PNG, WebP, HEIC 사진을 선택해주세요.")
        if not raw:
            raise ImageError("사진 파일이 비어 있거나 손상되어 있습니다.")
        if len(raw) > MAX_FILE_BYTES:
            raise ImageError("파일이 너무 큽니다. 사진은 한 장당 32MB까지 처리할 수 있어요.")
        with Image.open(io.BytesIO(raw), formats=INSPECT_FORMATS) as check:
            dimensions = check.size
            expected = check.format
            frames = getattr(check, "n_frames", 1)
            selected_frame = check.tell()
            if check.width * check.height > MAX_PIXELS:
                raise ImageError("사진 크기가 처리 가능한 범위를 넘었습니다. 5,000만 화소 이하의 사진을 선택해주세요.")
            # MPO is a JPEG still-image container (e.g. a phone photo plus an
            # auxiliary image); Pillow labels it is_animated merely for n_frames > 1.
            # HEIF similarly contains a primary still plus optional auxiliary images.
            # Preserve the decoder-selected primary; only timed formats are rejected.
            if expected in {"PNG", "WEBP", "GIF"} and frames > 1:
                raise ImageError("여러 프레임의 애니메이션 이미지는 지원하지 않습니다. 정지 사진을 선택해주세요.")
            if expected not in {*MIME_TYPES, "MPO"}:
                raise ImageError("지원하지 않는 이미지 형식입니다. JPG, PNG, WebP, HEIC·HEIF 사진을 선택해주세요.")
            check.verify()
        with Image.open(io.BytesIO(raw), formats=list(MIME_TYPES)) as source:
            # JPEG decoder scaling / compatible HEIF thumbnails reduce peak memory.
            # A square resize bound commutes with EXIF rotation; rotate only the small image.
            source.draft(None, (MAX_EDGE, MAX_EDGE))
            source.thumbnail((MAX_EDGE, MAX_EDGE), Image.Resampling.LANCZOS)
            ImageOps.exif_transpose(source, in_place=True)
            with source.convert("RGBA" if "A" in source.getbands() or "transparency" in source.info else "RGB") as pixels:
                # Copy pixels into a fresh image: EXIF/GPS/XMP and profiles never leave the server.
                with Image.new(pixels.mode, pixels.size) as clean:
                    clean.paste(pixels)
                    result = io.BytesIO()
                    clean.save(result, "WEBP", quality=86, method=4, exif=b"", icc_profile=None)
                    logger.info("Image optimized format=%s frames=%s selected_frame=%s input_suffix=%s input_mime=%s bytes=%d dimensions=%s output_bytes=%d output=%sx%s", expected, frames, selected_frame, suffix, mime, len(raw), dimensions, result.tell(), clean.width, clean.height)
                    return result.getvalue(), clean.width, clean.height
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, RuntimeError, EOFError, MemoryError, Image.DecompressionBombError) as error:
        # Never log filenames, EXIF, GPS, credentials or the request body.
        logger.warning("Image processing failed format=%s frames=%s selected_frame=%s input_suffix=%s input_mime=%s bytes=%d dimensions=%s error=%s reason=%s", expected, frames, selected_frame, suffix, mime, len(raw), dimensions, type(error).__name__, str(error) if isinstance(error, ImageError) else "decoder failure", exc_info=not isinstance(error, ImageError))
        if isinstance(error, ImageError):
            raise
        if isinstance(error, UnidentifiedImageError):
            known_header = raw.startswith((b'\xff\xd8', b'\x89PNG', b'RIFF')) or (len(raw) >= 12 and raw[4:8] == b'ftyp')
            message = "사진 파일이 손상되어 있습니다." if known_header else "지원되지 않는 이미지입니다. JPG, PNG, WebP, HEIC 사진을 선택해주세요."
        elif isinstance(error, Image.DecompressionBombError):
            message = "사진 크기가 처리 가능한 범위를 넘었습니다. 5,000만 화소 이하의 사진을 선택해주세요."
        elif isinstance(error, MemoryError):
            message = "사진을 처리하지 못했습니다. 잠시 후 다시 시도해주세요."
        else:
            message = "사진 파일이 손상되어 있어 처리하지 못했습니다."
        raise ImageError(message) from error


class ImageStore:
    def __init__(self, root, connect_db):
        self.root = Path(root).resolve()
        self.connect_db = connect_db
        for kind in (*KINDS, "ads", "best", "talk"):
            folder = self.root / kind
            if folder.is_symlink():
                raise RuntimeError("Upload directories must not be symlinks")
            folder.mkdir(parents=True, exist_ok=True)

    def path(self, relative):
        if not FILE_PATH.fullmatch(relative):
            raise ImageError("올바르지 않은 이미지 경로입니다.")
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root) or path.parent != self.root / relative.split('/')[0]:
            raise ImageError("올바르지 않은 이미지 경로입니다.")
        return path

    def list(self, kind, owner_id):
        with closing(self.connect_db()) as conn:
            rows = conn.execute(f"SELECT * FROM images WHERE {KINDS[kind]}=? ORDER BY sort_order", (owner_id,)).fetchall()
            refs = conn.execute('SELECT * FROM place_image_references WHERE place_id=? ORDER BY sort_order', (owner_id,)).fetchall() if kind == 'places' else []
        photos = [{**dict(row), "url": "/uploads/" + row["file_path"], "is_primary": row["sort_order"] == 0} for row in rows]
        photos.extend({**dict(row), 'is_primary': row['sort_order'] == 0} for row in refs)
        return sorted(photos, key=lambda row: row['sort_order'])

    def decorate(self, item, kind):
        item["legacy_image_url"] = item.get("image_url", "")
        item["images"] = self.list(kind, item["id"])
        if kind == "places":
            with closing(self.connect_db()) as conn:
                merged = conn.execute("SELECT i.* FROM images i JOIN places p ON p.id=i.place_id WHERE p.merged_into_id=? ORDER BY p.id,i.sort_order", (item["id"],)).fetchall()
                legacy = conn.execute("SELECT image_url FROM places WHERE merged_into_id=? AND image_url!='' ORDER BY id", (item["id"],)).fetchall()
                references = conn.execute('SELECT r.* FROM place_image_references r JOIN places p ON p.id=r.place_id WHERE p.merged_into_id=? ORDER BY p.id,r.sort_order', (item['id'],)).fetchall()
            # Keep overflow photos and their original records when merging two five-photo places.
            item["merged_images"] = [{**dict(r), "url": "/uploads/" + r["file_path"], "sort_order": 5+n, "is_primary": False} for n,r in enumerate(merged)]
            item['merged_images'].extend({**dict(r), 'is_primary': False} for r in references)
            for row in legacy:
                if safe_external_url(row["image_url"]):
                    item["merged_images"].append({"url": row["image_url"], "is_primary": False})
        else:
            from issue_gallery import gallery
            item["additional_images"] = gallery(self, item["id"])
            item["merged_images"] = []
        primary = next((image for image in item["images"] if image["is_primary"]), None)
        if primary:
            item["image_url"] = primary["url"]
        elif not item.get("image_url") and item["merged_images"]:
            item["image_url"] = item["merged_images"][0]["url"]
        return item

    async def prepare(self, form, kind, *, slots=None):
        plan = ImagePlan(self, kind)
        count = slots if slots is not None else (4 if kind == "places" else 1)
        uploads = [(key, value) for key, value in form.multi_items() if isinstance(value, UploadFile) and value.filename]
        valid_names = {f"image_{slot}" for slot in range(count)}
        if len(uploads) > count or len({key for key, _ in uploads}) != len(uploads) or any(key not in valid_names for key, _ in uploads):
            raise ImageError(f"사진은 최대 {count}장까지 가능합니다.")
        try:
            for slot in range(count):
                if form.get(f"remove_image_{slot}") == "1":
                    plan.remove.add(slot)
                upload = form.get(f"image_{slot}")
                if not isinstance(upload, UploadFile) or not upload.filename:
                    continue
                try:
                    output, width, height = await run_in_threadpool(optimize_upload, upload.file, upload.filename, upload.content_type or "")
                except ImageError as error:
                    raise upload_error(upload.filename, error) from error
                relative = f"{kind}/{uuid.uuid4().hex}.webp"
                plan.new[slot] = {"file_path": relative, "width": width, "height": height, "byte_size": len(output)}
                await run_in_threadpool(self.write, relative, output)
            return plan
        except OSError as exc:
            plan.discard()
            logger.exception("Image storage failed error=%s", type(exc).__name__)
            raise ImageError("사진 업로드 중 문제가 발생했습니다. 다시 시도해주세요.") from exc
        except BaseException:
            plan.discard()
            raise
        finally:
            for _, upload in uploads:
                await upload.close()

    def write(self, relative, data):
        with self.path(relative).open("xb") as target:
            target.write(data)

    def collect(self):
        with closing(self.connect_db()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            for row in conn.execute("SELECT file_path FROM image_file_gc").fetchall():
                relative = row[0]
                if relative.startswith("talk/") and conn.execute("SELECT 1 FROM talk_photos WHERE file_path=?", (relative,)).fetchone():
                    continue
                if conn.execute("SELECT 1 FROM images WHERE file_path=?", (relative,)).fetchone():
                    continue
                if conn.execute("SELECT 1 FROM issue_images WHERE file_path=?", (relative,)).fetchone():
                    continue
                if relative.startswith("ads/") and conn.execute("SELECT 1 FROM ads WHERE image_path=?", (relative,)).fetchone():
                    continue
                # An editor may have reused an uploaded file through the legacy URL field.
                if any(conn.execute(f"SELECT 1 FROM {table} WHERE instr(image_url,?)>0", ('/uploads/' + relative,)).fetchone()
                       for table in ("places", "news_posts", "best_collections")):
                    continue
                try:
                    self.path(relative).unlink(missing_ok=True)
                except (OSError, ImageError):
                    logger.warning("Image cleanup deferred")
                    continue
                conn.execute("DELETE FROM image_file_gc WHERE file_path=?", (relative,))

    def response(self, request, kind, filename):
        if kind not in {*KINDS, "best"}:
            return Response(status_code=404)
        try:
            path = self.path(f"{kind}/{filename}")
        except ImageError:
            return Response(status_code=404)
        with closing(self.connect_db()) as conn:
            covers = conn.execute("SELECT published,deleted_at FROM best_collections WHERE image_url=?",
                                  (f"/uploads/{kind}/{filename}",)).fetchall()
            # Only registered images are served; private/deleted content remains protected.
            rows = conn.execute("""SELECT CASE WHEN COALESCE(c.deleted_at,p.deleted_at) IS NULL THEN COALESCE(c.published,p.published) ELSE 0 END AS place_public,
                COALESCE(c.submitted_by_user_id,p.submitted_by_user_id) AS place_author,
                COALESCE(c.deleted_at,p.deleted_at) AS place_deleted,(n.published=1 AND n.approval_status='approved') AS issue_public,
                n.author_id,n.deleted_at FROM images i
                LEFT JOIN places p ON p.id=i.place_id LEFT JOIN places c ON c.id=p.merged_into_id
                LEFT JOIN news_posts n ON n.id=i.issue_id
                WHERE i.file_path=?
                UNION ALL SELECT 0,NULL,NULL,(n.published=1 AND n.approval_status='approved'),n.author_id,n.deleted_at
                FROM issue_images i JOIN news_posts n ON n.id=i.issue_id WHERE i.file_path=?""",
                (f"{kind}/{filename}",f"{kind}/{filename}")).fetchall()
        member = request.scope.get("member")
        admin = request.session.get("admin_id") or (member and member["role"] == "admin")
        allowed = any(admin or (row["published"] and row["deleted_at"] is None) for row in covers) or any(admin or row["place_public"] or
                      (member and row["place_deleted"] is None and row["place_author"] == member["id"]) or
                      (row["deleted_at"] is None and (row["issue_public"] or
                       (member and member["id"] == row["author_id"]))) for row in rows)
        if not allowed or not path.is_file():
            return Response(status_code=404)
        if request.query_params.get('variant') == 'marker':
            if kind != 'places':
                return Response(status_code=404)
            try:
                stat = path.stat()
                pixels = _marker_thumbnail(str(path), stat.st_mtime_ns, stat.st_size)
            except (OSError, ValueError, Image.DecompressionBombError):
                return Response(status_code=404)
            return Response(pixels, media_type='image/webp', headers={
                'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})
        return FileResponse(path, media_type="image/webp", headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


class ImagePlan:
    def __init__(self, store, kind):
        self.store, self.kind = store, kind
        self.new, self.remove = {}, set()

    def discard(self):
        for image in self.new.values():
            self.store.path(image["file_path"]).unlink(missing_ok=True)

    def delete_owner(self, conn, owner_id):
        column = KINDS[self.kind]
        conn.execute(f"INSERT OR IGNORE INTO image_file_gc SELECT file_path FROM images WHERE {column}=?", (owner_id,))
        conn.execute(f"DELETE FROM images WHERE {column}=?", (owner_id,))
        if self.kind == 'places':
            conn.execute('DELETE FROM place_image_references WHERE place_id=?', (owner_id,))

    def apply(self, conn, owner_id):
        column = KINDS[self.kind]
        for slot in self.remove | self.new.keys():
            if self.kind == 'places':
                conn.execute('DELETE FROM place_image_references WHERE place_id=? AND sort_order=?', (owner_id,slot))
            conn.execute(f"INSERT OR IGNORE INTO image_file_gc SELECT file_path FROM images WHERE {column}=? AND sort_order=?", (owner_id, slot))
            conn.execute(f"DELETE FROM images WHERE {column}=? AND sort_order=?", (owner_id, slot))
            if image := self.new.get(slot):
                conn.execute(f"INSERT INTO images({column},file_path,width,height,byte_size,sort_order) VALUES (?,?,?,?,?,?)",
                             (owner_id, image["file_path"], image["width"], image["height"], image["byte_size"], slot))

    @contextmanager
    def transaction(self):
        try:
            with closing(self.store.connect_db()) as conn, conn:
                conn.execute("BEGIN IMMEDIATE")
                yield conn
        except BaseException:
            self.discard()
            raise
        self.store.collect()
