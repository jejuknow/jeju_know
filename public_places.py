"""Allowlisted public transport data; database rows are never API contracts."""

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
