"""Public marker thumbnails keep originals, publication and PICK semantics intact."""
import io
import hashlib
import unittest
from uuid import uuid4

from PIL import Image
from auth_security import hash_password
from image_uploads import marker_thumbnail_url
from public_places import MAP_FIELDS
from test_community import CommunityTest


class MapPhotoTest(unittest.TestCase):
    setUp = CommunityTest.setUp
    tearDown = CommunityTest.tearDown
    rows = CommunityTest.rows
    execute = CommunityTest.execute
    csrf = CommunityTest.csrf
    post = CommunityTest.post
    form = CommunityTest.form
    create = CommunityTest.create
    def place(self, **values):
        place = CommunityTest.place(self, **values)
        # Current registration may hold photo-less submissions. This fixture
        # represents an already-public place without weakening that policy.
        self.execute('UPDATE places SET published=1 WHERE id=?', (place['id'],))
        return place

    @classmethod
    def setUpClass(cls):
        cls.password_hash = hash_password('community-test-secret')

    def photo(self, place):
        relative = 'places/' + uuid4().hex + '.webp'
        path = self.app.state.image_store.path(relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        with Image.new('RGB', (1200, 800), 'navy') as image:
            image.save(path, 'WEBP')
        self.execute('INSERT INTO images(place_id,file_path,width,height,byte_size,sort_order) VALUES (?,?,?,?,?,0)',
                     (place['id'], relative, 1200, 800, path.stat().st_size))
        return path, '/uploads/' + relative

    def test_small_derivative_original_preservation_and_public_allowlist(self):
        place = self.place()
        path, url = self.photo(place)
        before = self.rows('SELECT * FROM places'), self.rows('SELECT * FROM images'), hashlib.sha256(path.read_bytes()).hexdigest()
        public = self.visitor.get('/api/places?view=map').json()[0]
        self.assertEqual(set(public), set(MAP_FIELDS) | {'thumbnail_url', 'classification_terms'})
        self.assertEqual(public['thumbnail_url'], url + '?variant=marker')
        response = self.visitor.get(public['thumbnail_url'])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers['cache-control'], 'no-store')
        self.assertEqual(response.headers['content-type'], 'image/webp')
        with Image.open(io.BytesIO(response.content)) as image:
            self.assertEqual(image.size, (160, 160))
        with Image.open(io.BytesIO(self.visitor.get(url).content)) as original:
            self.assertEqual(original.size, (1200, 800))
        self.assertLess(len(response.content), path.stat().st_size)
        self.assertEqual(before, (self.rows('SELECT * FROM places'), self.rows('SELECT * FROM images'), hashlib.sha256(path.read_bytes()).hexdigest()))

    def test_cached_thumbnail_does_not_bypass_visibility_or_deletion(self):
        place = self.place()
        path, url = self.photo(place)
        url += '?variant=marker'
        self.assertEqual(self.visitor.get(url).status_code, 200)
        self.execute('UPDATE places SET published=0 WHERE id=?', (place['id'],))
        self.assertEqual(self.visitor.get(url).status_code, 404)
        self.assertEqual(self.visitor.get('/api/places?view=map').json(), [])
        self.assertEqual(self.member.get(url).status_code, 200)
        self.assertEqual(self.other.get(url).status_code, 404)
        self.execute('UPDATE places SET published=1 WHERE id=?', (place['id'],))
        self.assertEqual(self.visitor.get(url).status_code, 200)
        path.unlink()  # test temporary file only; cached bytes must not resurrect it
        self.assertEqual(self.visitor.get(url).status_code, 404)
        self.assertEqual(self.visitor.get('/uploads/places/'+'a'*32+'.webp?variant=marker').status_code, 404)

    def test_map_status_filter_and_other_public_routes_are_read_only(self):
        user = self.place(name='사진 없는 사용자 장소')
        verified = self.place(name='확인 장소', address='제주시 점검로 456')
        pick = self.place(name='추천 장소', address='제주시 점검로 789')
        for place in (verified, pick):
            self.execute("UPDATE places SET verification_status='jejuno_verified' WHERE id=?", (place['id'],))
        self.execute('INSERT INTO place_pick_periods(place_id,year,month,is_active) VALUES (?,?,?,1)',
                     (verified['id'], self.now.year, self.now.month))
        self.execute('UPDATE places SET is_pick=1 WHERE id=?', (pick['id'],))
        before = self.rows('SELECT * FROM places'), self.rows('SELECT * FROM place_pick_periods')
        places = {p['id']: p for p in self.visitor.get('/api/places?view=map').json()}
        self.assertEqual(places[user['id']]['thumbnail_url'], '')
        self.assertEqual(places[user['id']]['verification_status'], 'unverified')
        self.assertTrue(places[pick['id']]['is_pick'])
        self.assertEqual(places[pick['id']]['verification_status'], 'jejuno_verified')
        self.assertEqual([p['id'] for p in self.visitor.get('/api/places?view=map&pick=current').json()], [pick['id']])
        self.assertEqual(len(self.visitor.get('/api/places?view=map&category=cafe').json()), 3)
        self.assertEqual(self.visitor.get('/api/places?view=map&category=food').json(), [])
        for route in ('/', '/map', '/find', '/new', '/best', '/place/'+user['slug']):
            self.assertEqual(self.visitor.get(route).status_code, 200, route)
        self.assertEqual(self.member.get('/map/register').status_code, 200)
        self.assertEqual(before, (self.rows('SELECT * FROM places'), self.rows('SELECT * FROM place_pick_periods')))

    def test_local_photo_priority_and_no_remote_fetch(self):
        primary = '/uploads/places/'+'a'*32+'.webp'
        secondary = '/uploads/places/'+'b'*32+'.webp'
        self.assertEqual(marker_thumbnail_url({'image_url':primary,'images':[{'url':secondary}]}), primary+'?variant=marker')
        self.assertEqual(marker_thumbnail_url({'image_url':'https://example.com/photo.jpg','images':[{'url':secondary}]}), secondary+'?variant=marker')
        self.assertEqual(marker_thumbnail_url({'image_url':'https://example.com/photo.jpg'}), '')
        self.assertEqual(marker_thumbnail_url({'image_url':'/uploads/places/../private.webp'}), '')
