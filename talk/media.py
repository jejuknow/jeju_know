"""Share the existing decoder, WebP storage and garbage queue. No public static mount."""
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

from fastapi.responses import FileResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from admin_roles import identity, SUPER
from image_uploads import optimize_upload, FORMATS, ImageError
from .common import need, Invalid, uid, blocked


async def prepare(form, maximum):
    files = [f for f in form.getlist("photos") if isinstance(f, UploadFile) and f.filename]
    need(len(files) <= maximum, f"사진은 최대 {maximum}장까지 등록할 수 있어요.", "photos")
    result = []
    for file in files:
        need(Path(file.filename).suffix.lower() in FORMATS, "지원하지 않는 사진 확장자입니다.", "photos")
        try:
            data, _, _ = await run_in_threadpool(optimize_upload, file.file, file.filename, file.content_type or "")
        except ImageError as e:
            raise Invalid(str(e), "photos")
        result.append(data)
    return result


def photos(c, key, row_id):
    return [dict(row) for row in c.execute(f"""SELECT id,file_path,'/uploads/'||file_path url FROM talk_photos
                        WHERE {key}=? ORDER BY position""", (row_id,))]


@contextmanager
def transaction(db, store):
    created = []
    try:
        with closing(db()) as c, c:
            c.execute("BEGIN IMMEDIATE")
            yield c, created
    except BaseException:
        for path in created:
            store.path(path).unlink(missing_ok=True)
        raise
    # As in ImageStore, a pending removal survives a restart. Only touch the
    # queue after the reference updates have committed.
    with closing(db()) as c:
        if c.execute("SELECT 1 FROM image_file_gc WHERE file_path LIKE 'talk/%' LIMIT 1").fetchone():
            store.collect()


def save_photos(c, store, created, form, uploads, key, row_id, maximum):
    old = {str(row["id"]): row["file_path"] for row in photos(c, key, row_id)}
    order = form.getlist("order")
    if not form.get("ordered"):
        order = ([] if form.get("remove") or (key == "faq_id" and uploads) else list(old)) + ["new"] * len(uploads)
    need(len(order) <= maximum and order.count("new") == len(uploads), "사진 수를 확인해주세요.", "photos")
    # Park old positions outside the allowed range. Stable IDs survive inserting
    # a new cover before an existing photo, including when it has the largest ID.
    c.execute(f"UPDATE talk_photos SET position=position+10 WHERE {key}=?", (row_id,))
    incoming = iter(uploads)
    for pos, item in enumerate(order):
        if item == "new":
            path = f"talk/{uuid.uuid4().hex}.webp"
            try:
                store.write(path, next(incoming))
            except FileExistsError:
                raise Invalid("사진을 다시 저장해주세요.", "photos", 503)
            except OSError:
                store.path(path).unlink(missing_ok=True)
                raise Invalid("사진을 저장하지 못했어요. 다시 시도해주세요.", "photos", 503)
            created.append(path)
            c.execute(f"INSERT INTO talk_photos({key},file_path,position) VALUES(?,?,?)", (row_id, path, pos))
        else:
            need(item in old, "사진이 변경되었습니다. 다시 확인해주세요.", "photos")
            old.pop(item)
            c.execute(f"UPDATE talk_photos SET position=? WHERE id=? AND {key}=?", (pos, item, row_id))
    c.execute(f"DELETE FROM talk_photos WHERE {key}=? AND position>=10", (row_id,))
    c.executemany("INSERT OR IGNORE INTO image_file_gc VALUES(?)", [(path,) for path in old.values()])


def response(request, store, filename):
    relative = "talk/" + filename
    with closing(store.connect_db()) as c:
        record = c.execute("""SELECT p.user_id,p.status,f.published FROM talk_photos i
                           LEFT JOIN talk_posts p ON p.id=i.post_id LEFT JOIN talk_faqs f ON f.id=i.faq_id
                           WHERE i.file_path=?""", (relative,)).fetchone()
        admin = (identity(request) or {}).get("role") == SUPER
        if not record or (not admin and not (record["published"] or
                (record["status"] == "visible" and not blocked(c, uid(request), record["user_id"])))):
            return Response(status_code=404)
        path = store.path(relative)
        if not path.is_file():
            return Response(status_code=404)
        return FileResponse(path, media_type="image/webp", headers={"Cache-Control": "private, no-store"})
