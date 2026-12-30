"""Shared DB classifications and public search used by home, list and map."""
from taxonomy_migrations import json_list, legacy_term_ids
from community_migrations import today
from admin_settings import catalog
from new_visibility import new_clause
from restaurant_taxonomy import branch_terms, descendants, official_terms, validate_link_selection

def navigation_order(categories):
    return sorted(categories, key=lambda c: (c["sort_order"], c["id"]))


def taxonomy(conn, regions, companions, include_inactive=False):
    rows = [dict(r) for r in conn.execute("SELECT * FROM categories ORDER BY sort_order,id")]
    parents = navigation_order([r for r in rows if r["type"] == "place" and (include_inactive or r["is_active"])])
    selectable_ids = {r['id'] for parent in parents for r in official_terms(conn, parent['id'])}
    visible_ids = {r['id'] for parent in parents for r in branch_terms(conn, parent['id'])} if include_inactive else selectable_ids
    terms = [{**r, 'selectable': r['id'] in selectable_ids} for r in rows if r['id'] in visible_ids]
    region_items, companion_items = catalog(conn, 'region', include_inactive), catalog(conn, 'companion', include_inactive)
    return {"categories": parents, "terms": terms, "cafe_focus": catalog(conn, 'cafe_focus', include_inactive),
            "cafe_focus_labels": {i['value']:i['label'] for i in catalog(conn, 'cafe_focus', True)},
            "region_labels": {i['value']:i['label'] for i in catalog(conn, 'region', True)},
            "companion_labels": {i['value']:i['label'] for i in catalog(conn, 'companion', True)},
            "regions": [i['value'] for i in region_items], "companions": [i['value'] for i in companion_items]}


def linked_ids(conn, place_id):
    return [r[0] for r in conn.execute("SELECT category_id FROM place_category_links WHERE place_id=?", (place_id,))]


def validate_terms(conn, data, existing=None):
    previous = linked_ids(conn, existing["id"]) if existing else []
    cafe = conn.execute("SELECT slug FROM categories WHERE id=?", (data["category_id"],)).fetchone()
    is_cafe = cafe and cafe[0] == "cafe"
    if data["term_ids"] is None:  # Old clients keep associations and may still submit legacy tags.
        candidates = set(previous + ([] if cafe and cafe[0] in ('cafe', 'food') else legacy_term_ids(conn, data["category_id"], data["features"])))
        data["term_ids"] = [r['id'] for r in branch_terms(conn, data['category_id']) if r['id'] in candidates]
        return None
    try:
        selected = list(dict.fromkeys(int(v) for v in data["term_ids"]))
    except (ValueError, TypeError):
        return "세부 분류를 확인해 주세요."
    branch = {r['id'] for r in branch_terms(conn, data['category_id'])}
    selectable = {r['id'] for r in official_terms(conn, data['category_id'])}
    allowed = selectable | (set(previous) & branch)
    if len(selected) > 100 or not set(selected).issubset(allowed):
        return "선택한 상위 카테고리의 활성 세부 분류를 선택해 주세요."
    if cafe and cafe[0] == 'food':
        try:
            validate_link_selection(conn, data['category_id'], selected, previous)
        except ValueError as exc:
            return str(exc)
    data["term_ids"] = selected
    if is_cafe:
        # Hidden legacy/inactive values must survive an unrelated admin form save.
        hidden = branch - selectable
        data["term_ids"] = sorted(set(selected) | (set(previous) & hidden))
    return None


def save_links(conn, place_id, term_ids):
    term_ids = list(dict.fromkeys(term_ids))
    place = conn.execute('SELECT p.category_id,c.slug FROM places p JOIN categories c ON c.id=p.category_id WHERE p.id=?', (place_id,)).fetchone()
    if place and place['slug'] == 'food':
        validate_link_selection(conn, place['category_id'], term_ids, linked_ids(conn, place_id))
    conn.execute("DELETE FROM place_category_links WHERE place_id=?", (place_id,))
    conn.executemany("INSERT INTO place_category_links(place_id,category_id) VALUES (?,?)", [(place_id, i) for i in term_ids])


def public_search(conn, category="", q="", region="", companion="", detail="", condition="", pick="", new="", focus="", cuisine="", *, map_view=False):
    if any(len(v) > limit for v, limit in ((category, 80), (q, 200), (region, 100), (companion, 1000), (detail, 8100), (condition, 40))):
        return []
    # Retired orientation filters are never reinterpreted as specific cafe features.
    if focus:
        return []
    clauses, params = ["p.published=1", "COALESCE(p.is_example,0)=0", "p.deleted_at IS NULL", "p.merged_into_id IS NULL"], []
    if pick not in ("", "1", "current") or new not in ("", "current"):
        return []
    if pick:
        clauses.append("p.is_pick=1")
    if new:
        clause, values = new_clause(today())
        clauses.append(clause)
        params.extend(values)
    if category:
        clauses.append("c.slug=? AND c.type='place' AND c.is_active=1")
        params.append(category)
    if q.strip():
        clauses.append("(instr(lower(p.name || ' ' || p.one_line || ' ' || p.region || ' ' || p.address || ' ' || CASE WHEN c.slug='cafe' THEN '' ELSE p.features END || ' ' || COALESCE(p.signature_menu,'') || ' ' || COALESCE(p.recommended_menu,'')),lower(?))>0 OR EXISTS(SELECT 1 FROM place_category_links ql JOIN categories qt ON qt.id=ql.category_id WHERE ql.place_id=p.id AND qt.parent_id=p.category_id AND qt.type='cafe_feature' AND qt.is_active=1 AND qt.is_legacy=0 AND instr(lower(qt.name),lower(?))>0))")
        params.extend([q.strip(), q.strip()])
    details = list(dict.fromkeys(v for v in detail.split(",") if v))
    if details or cuisine:
        # Unknown, inactive and mismatched terms produce no results; never silently relax filters.
        root = conn.execute("SELECT id FROM categories WHERE slug=? AND type='place' AND is_active=1", (category,)).fetchone()
        allowed = {r['slug']:r for r in official_terms(conn, root[0])} if root else {}
        if root and category == 'food':
            # Old shared URLs can still find linked historical records. These terms
            # never appear in new choices or pass registration/import validation.
            allowed.update({r['slug']: r for r in branch_terms(conn, root[0], active=True)
                            if r['type'] == 'restaurant_subcategory' and r['is_legacy']})
        if len(details) > 100 or not set(details).issubset(allowed) or len(cuisine)>80:
            return []
        if cuisine:
            main = allowed.get(cuisine)
            if category != 'food' or not main or main['parent_id'] != root[0] or main['is_legacy']:
                return []
            valid = {r['slug'] for r in descendants(conn, main['id'], active=True)}
            if not set(details).issubset(valid):
                return []
        ids = {r['id'] for slug in (details or [cuisine]) for r in descendants(conn, allowed[slug]['id'], active=True) if r['slug'] in allowed}
        clauses.append("EXISTS(SELECT 1 FROM place_category_links l WHERE l.place_id=p.id AND l.category_id IN (" + ",".join("?" for _ in ids) + "))")
        params.extend(sorted(ids))
    order = "p.is_pick DESC,p.updated_at DESC,p.id DESC"
    if new == "current" and not map_view:
        # NEW includes manually featured places without a known opening month.
        order = ("CASE WHEN p.opened_year IS NULL OR p.opened_month IS NULL THEN NULL "
                 "ELSE p.opened_year * 12 + p.opened_month END DESC, "
                 "p.name COLLATE NOCASE, p.id")
    rows = conn.execute("SELECT p.*,c.slug AS category_slug FROM places p LEFT JOIN categories c ON c.id=p.category_id WHERE " + " AND ".join(clauses) + " ORDER BY " + order, params).fetchall()
    region_label = lambda v: {"제주시": "제주시내", "서귀포시": "서귀포시내"}.get(v, v)
    companions = [v for v in companion.split(",") if v]
    results = []
    for row in rows:
        if region and region_label(row["region"]) != region_label(region):
            continue
        if not all(v in json_list(row["companions"]) for v in companions):
            continue
        if condition:
            if condition != "rain" or not any(v in ("비오는날", "비올때", "비 오는 날", "비올때 추천") for v in json_list(row["features"])):
                continue
        results.append(row)
    return results
