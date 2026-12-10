"""Shared public navigation, stored atomically in the existing settings catalog."""
import hashlib
import json
import re
from datetime import datetime, timezone
from urllib.parse import unquote, urlsplit

from admin_settings import read_settings, write_setting
from auth_security import safe_external_url
from sqlite_migrations import verified_migration

KEY = 'site_links'
VERSION = '20261210_site_links'
FLAGS = ('show_header', 'show_footer', 'open_new_tab', 'is_active')


def valid_url(value, kind):
    if not value or len(value) > 2000 or re.search(r'[\s<>"\'\\\x00-\x1f\x7f]', value):
        return False
    try:
        parsed = urlsplit(value)
        if kind == 'external':
            return parsed.scheme == 'https' and safe_external_url(value)
        if kind != 'internal' or not value.startswith('/') or parsed.scheme or parsed.netloc:
            return False
        # Browsers normalize slashes/control characters before resolving links.
        decoded = value
        for _ in range(4):
            decoded = unquote(decoded)
            if decoded.startswith('//') or re.search(r'[\\\x00-\x1f\x7f]', decoded):
                return False
        return True
    except ValueError:
        return False


def read_links(conn):
    row = conn.execute('SELECT value FROM site_settings WHERE key=?', (KEY,)).fetchone()
    return sorted(json.loads(row[0]) if row else [], key=lambda item: (item['sort_order'], item['id']))


def state(items):
    return {'version': hashlib.sha256(json.dumps(items, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
            'items': items}


def public_context(conn):
    # One query for desktop header, mobile menu and footer. Never seed at read time.
    links = [r for r in read_links(conn) if r['is_active'] and valid_url(r['url'], r['link_type'])]
    return {'header_links': [r for r in links if r['show_header']],
            'footer_links': [r for r in links if r['show_footer']]}


def migrate(database):
    with verified_migration(database, VERSION, 'jejuno-before-site-links') as conn:
        if conn is None or conn.execute('SELECT 1 FROM site_settings WHERE key=?', (KEY,)).fetchone():
            return
        settings = read_settings(conn)
        stamp = datetime.now(timezone.utc).isoformat()
        seeds = []
        if settings['instagram_url']:
            seeds.append(('인스타그램', settings['instagram_url'], 'external', True, True))
        seeds.extend([('오픈채팅', settings['openchat_url'], 'external', True, True),
                      ('광고·제휴', '/partnership', 'internal', True, False),
                      ('문의하기', '/contact', 'internal', False, False)])
        links = [{'id': i, 'label': label, 'url': url, 'link_type': kind,
                  'show_header': header, 'show_footer': True, 'open_new_tab': new_tab,
                  'is_active': True, 'sort_order': i, 'created_at': stamp, 'updated_at': stamp}
                 for i, (label, url, kind, header, new_tab) in enumerate(seeds, 1)]
        write_setting(conn, KEY, links)


class Conflict(ValueError):
    pass


def check_version(items, version):
    if version != state(items)['version']:
        raise Conflict('다른 변경이 먼저 저장되었습니다. 최신 목록을 새로고침해주세요.')


def save_items(conn, items):
    stamp = datetime.now(timezone.utc).isoformat()
    for order, item in enumerate(items, 1):
        if item['sort_order'] != order:
            item['updated_at'] = stamp
        item['sort_order'] = order
    write_setting(conn, KEY, items)


def save_link(conn, form, link_id=None):
    items = read_links(conn)
    check_version(items, str(form.get('version', '')))
    old = next((r for r in items if r['id'] == link_id), None)
    if link_id is not None and old is None:
        raise Conflict('링크를 찾을 수 없습니다. 최신 목록을 확인해주세요.')
    label = str(form.get('label', '')).strip()
    url = str(form.get('url', '')).strip()
    kind = str(form.get('link_type', ''))
    if not label or len(label) > 40 or any(ord(c) < 32 or ord(c) == 127 for c in label):
        raise ValueError('링크 이름을 1~40자로 입력해주세요.')
    if not valid_url(url, kind):
        raise ValueError('유효한 주소를 입력해주세요. 내부 페이지는 /로 시작하고 외부 링크는 https:// 주소를 사용해주세요.')
    try:
        position = int(form.get('sort_order', len(items) + 1))
        if not 1 <= position <= len(items) + (0 if old else 1):
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError('목록 범위 안의 순서를 입력해주세요.') from None
    stamp = datetime.now(timezone.utc).isoformat()
    item = {**(old or {'id': max((r['id'] for r in items), default=0) + 1, 'created_at': stamp}),
            'label': label, 'url': url, 'link_type': kind, 'sort_order': position, 'updated_at': stamp,
            **{key: form.get(key) == '1' for key in FLAGS}}
    remaining = [r for r in items if r['id'] != link_id]
    remaining.insert(position - 1, item)
    save_items(conn, remaining)
    return item


def toggle(conn, link_id, form):
    items = read_links(conn)
    check_version(items, str(form.get('version', '')))
    field = str(form.get('field', 'is_active'))
    if field not in FLAGS or form.get(field) not in ('0', '1'):
        raise ValueError('변경할 설정을 확인해주세요.')
    item = next((r for r in items if r['id'] == link_id), None)
    if item is None:
        raise Conflict('링크를 찾을 수 없습니다. 최신 목록을 확인해주세요.')
    item[field] = form[field] == '1'
    item['updated_at'] = datetime.now(timezone.utc).isoformat()
    save_items(conn, items)
    return item


def reorder(conn, form):
    items = read_links(conn)
    check_version(items, str(form.get('version', '')))
    try:
        ids = json.loads(str(form.get('ordered_ids', '')))
        if (not isinstance(ids, list) or any(type(i) is not int for i in ids)
                or len(ids) != len(items) or set(ids) != {r['id'] for r in items}):
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError('전체 링크의 순서를 확인해주세요.') from None
    by_id = {r['id']: r for r in items}
    save_items(conn, [by_id[i] for i in ids])
