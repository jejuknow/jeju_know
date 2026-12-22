"""Allowlisted public transport data; database rows are never API contracts."""
import re
from urllib.parse import parse_qsl, urlencode, urlsplit


def place_return_link(request):
    """Keep detail and share URLs clean. Only replay public discovery filters."""
    fallback = '/find', '장소 찾기'
    try:
        source = urlsplit(request.headers.get('referer', ''))
    except ValueError:
        return fallback
    if (source.scheme, source.netloc) != (request.url.scheme, request.url.netloc):
        return fallback

    path = source.path
    if re.fullmatch(r'/best(?:/(?:ranking/)?[a-zA-Z0-9_-]+)?', path):
        return path, 'BEST로 돌아가기'
    labels = {'/find': 'FIND 결과로', '/places': 'FIND 결과로',
              '/map': '지도로 돌아가기', '/new': 'NEW로 돌아가기'}
    allowed = {'category', 'cuisine', 'region', 'companion', 'detail', 'focus',
               'q', 'condition', 'pick', 'new'}
    if path == '/map':
        allowed.add('place')
    filters = [(k, v) for k, v in parse_qsl(source.query) if k in allowed]
    if path == '/' and filters:  # The home finder uses the same query as /find.
        path = '/find'
    if path not in labels:
        return fallback
    query = '?' + urlencode(filters) if filters else ''
    anchor = '#places' if path == '/find' else ''
    return path + query + anchor, labels[path]


# Templates need the full decorated model; JSON clients only need these summaries.
CARD_FIELDS = (
    'id', 'name', 'slug', 'category', 'category_slug', 'region', 'region_label',
    'image_url', 'emoji', 'one_line', 'signature_menu', 'detail_features',
    'companions', 'features_public', 'is_pick', 'is_new', 'opening_label',
    'status_label', 'status_tone', 'pick_note',
)
MAP_FIELDS = (
    'id', 'name', 'slug', 'category', 'category_slug', 'region', 'region_label',
    'latitude', 'longitude', 'has_coordinates', 'image_url', 'emoji', 'one_line',
    'signature_menu', 'companions', 'is_pick', 'is_new', 'opening_label',
    'status_label', 'status_tone', 'source_type', 'verification_status', 'pick_note',
    'review_count', 'review_average',
)


def summary(place, *, map_view=False):
    result = {key: place.get(key) for key in (MAP_FIELDS if map_view else CARD_FIELDS)}
    # Keep the API field for existing cards without consulting archived periods.
    result['pick_note'] = (place.get('reason') or '') if place.get('is_pick') else ''
    if map_view:
        from image_uploads import marker_thumbnail_url
        result['thumbnail_url'] = marker_thumbnail_url(place)
        result['classification_terms'] = [
            {key: term[key] for key in ('name', 'type')}
            for term in place.get('classification_terms', [])
        ]
    return result
