#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
REF Procom 看板 · 极简后端（无第三方依赖，Python 3.8+）

功能：
  GET  /api/state        读取整份数据（型号、卖点、各语言文案）
  PUT  /api/state        保存整份数据 + 追加操作日志（需 X-Edit-Key）
  GET  /api/logs         读取操作日志（需 X-Admin-Key，仅管理员）
  GET  /api/health       健康检查
  其余路径               托管 public/ 下的静态文件（/ 对应 index.html）

环境变量：
  PROCOM_PORT       端口，默认 8080
  PROCOM_DB         数据库路径，默认 ./data/procom.db
  PROCOM_EDIT_KEY   编辑口令，默认 2026（前端「编辑模式」输入的就是这个）
  PROCOM_ADMIN_KEY  日志口令，默认 2026（建议改成与编辑口令不同）
  PROCOM_BASIC      可选，形式 user:pass，设置后全站需要 HTTP Basic 认证
"""

import base64
import json
import os
import sqlite3
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

BASE = os.path.dirname(os.path.abspath(__file__))
PUBLIC = os.path.join(BASE, 'public')
DB_PATH = os.environ.get('PROCOM_DB', os.path.join(BASE, 'data', 'procom.db'))
EDIT_KEY = os.environ.get('PROCOM_EDIT_KEY', '2026')
ADMIN_KEY = os.environ.get('PROCOM_ADMIN_KEY', '2026')
BASIC = os.environ.get('PROCOM_BASIC', '')
PORT = int(os.environ.get('PROCOM_PORT', '8080'))

MIME = {
    '.html': 'text/html; charset=utf-8', '.js': 'application/javascript; charset=utf-8',
    '.css': 'text/css; charset=utf-8', '.json': 'application/json; charset=utf-8',
    '.svg': 'image/svg+xml', '.png': 'image/png', '.jpg': 'image/jpeg',
    '.ico': 'image/x-icon', '.woff2': 'font/woff2',
}


def connect():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.execute('PRAGMA journal_mode=WAL')
    con.execute('CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY CHECK (id = 1),'
                ' rev INTEGER NOT NULL, body TEXT NOT NULL, updated_at TEXT NOT NULL)')
    con.execute('CREATE TABLE IF NOT EXISTS logs (id INTEGER PRIMARY KEY AUTOINCREMENT,'
                ' ts TEXT NOT NULL, user TEXT NOT NULL, body TEXT NOT NULL)')
    con.commit()
    return con


def seed_if_empty():
    """首次启动时用 data/seed.json 初始化数据。"""
    con = connect()
    row = con.execute('SELECT COUNT(*) FROM state').fetchone()
    if row[0] == 0:
        seed_path = os.path.join(BASE, 'data', 'seed.json')
        if os.path.exists(seed_path):
            with open(seed_path, encoding='utf-8') as f:
                body = f.read()
            json.loads(body)  # 校验
            con.execute('INSERT INTO state (id, rev, body, updated_at) VALUES (1, 1, ?, ?)',
                        (body, time.strftime('%Y-%m-%dT%H:%M:%S')))
            con.commit()
            print('[init] 已从 seed.json 初始化数据')
    con.close()


class Handler(BaseHTTPRequestHandler):
    server_version = 'ProcomBoard/1.0'

    # ---------- 基础工具 ----------
    def _json(self, code, obj):
        raw = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.end_headers()
        self.wfile.write(raw)

    def _body(self):
        length = int(self.headers.get('Content-Length') or 0)
        if length <= 0 or length > 32 * 1024 * 1024:
            return None
        try:
            return json.loads(self.rfile.read(length).decode('utf-8'))
        except Exception:
            return None

    def _authorized(self):
        if not BASIC:
            return True
        auth = self.headers.get('Authorization', '')
        if not auth.startswith('Basic '):
            return False
        try:
            return base64.b64decode(auth[6:]).decode('utf-8') == BASIC
        except Exception:
            return False

    def _ask_auth(self):
        self.send_response(401)
        self.send_header('WWW-Authenticate', 'Basic realm="REF Procom"')
        self.send_header('Content-Length', '0')
        self.end_headers()

    # ---------- GET ----------
    def do_GET(self):
        if not self._authorized():
            return self._ask_auth()
        path = urlparse(self.path).path
        qs = parse_qs(urlparse(self.path).query)

        if path == '/api/health':
            return self._json(200, {'ok': True, 'time': time.strftime('%Y-%m-%dT%H:%M:%S')})

        if path == '/api/state':
            con = connect()
            row = con.execute('SELECT rev, body, updated_at FROM state WHERE id = 1').fetchone()
            con.close()
            if not row:
                return self._json(404, {'error': 'no state'})
            return self._json(200, {'rev': row[0], 'state': json.loads(row[1]), 'updatedAt': row[2]})

        if path == '/api/logs':
            if (self.headers.get('X-Admin-Key') or '') != ADMIN_KEY:
                return self._json(403, {'error': 'admin key required'})
            limit = min(int(qs.get('limit', ['500'])[0] or 500), 2000)
            con = connect()
            rows = con.execute('SELECT ts, user, body FROM logs ORDER BY id DESC LIMIT ?', (limit,)).fetchall()
            con.close()
            out = []
            for ts, u, body in rows:
                try:
                    item = json.loads(body)
                except Exception:
                    item = {'raw': body}
                item.setdefault('user', u)
                item.setdefault('ts', ts)
                out.append(item)
            return self._json(200, {'logs': out, 'total': len(out)})

        return self._static(path)

    # ---------- PUT ----------
    def do_PUT(self):
        if not self._authorized():
            return self._ask_auth()
        path = urlparse(self.path).path
        if path != '/api/state':
            return self._json(404, {'error': 'not found'})
        if (self.headers.get('X-Edit-Key') or '') not in (EDIT_KEY, ADMIN_KEY):
            return self._json(403, {'error': 'edit key required'})

        payload = self._body()
        if not payload or 'state' not in payload:
            return self._json(400, {'error': 'bad payload'})
        client_rev = int(payload.get('rev') or 0)
        state = payload['state']
        logs = payload.get('log') or []

        con = connect()
        try:
            con.execute('BEGIN IMMEDIATE')
            row = con.execute('SELECT rev FROM state WHERE id = 1').fetchone()
            if row is None:
                if client_rev not in (0,):
                    con.rollback()
                    return self._json(409, {'error': 'conflict', 'rev': 0, 'state': None})
                con.execute('INSERT INTO state (id, rev, body, updated_at) VALUES (1, 1, ?, ?)',
                            (json.dumps(state, ensure_ascii=False), time.strftime('%Y-%m-%dT%H:%M:%S')))
                new_rev = 1
            else:
                cur_rev = row[0]
                if client_rev != cur_rev:
                    latest = con.execute('SELECT rev, body FROM state WHERE id = 1').fetchone()
                    con.rollback()
                    return self._json(409, {'error': 'conflict', 'rev': latest[0],
                                             'state': json.loads(latest[1])})
                new_rev = cur_rev + 1
                con.execute('UPDATE state SET rev = ?, body = ?, updated_at = ? WHERE id = 1',
                            (new_rev, json.dumps(state, ensure_ascii=False),
                             time.strftime('%Y-%m-%dT%H:%M:%S')))
            for entry in logs:
                con.execute('INSERT INTO logs (ts, user, body) VALUES (?, ?, ?)',
                            (str(entry.get('ts') or ''), str(entry.get('user') or ''),
                             json.dumps(entry, ensure_ascii=False)))
            con.commit()
        except Exception as e:
            con.rollback()
            con.close()
            return self._json(500, {'error': str(e)})
        con.close()
        return self._json(200, {'rev': new_rev, 'savedAt': time.strftime('%Y-%m-%dT%H:%M:%S')})

    # ---------- POST /api/auth ----------
    def do_POST(self):
        if not self._authorized():
            return self._ask_auth()
        if urlparse(self.path).path != '/api/auth':
            return self._json(404, {'error': 'not found'})
        key = self.headers.get('X-Edit-Key') or ''
        if key not in (EDIT_KEY, ADMIN_KEY):
            return self._json(403, {'ok': False, 'admin': False})
        return self._json(200, {'ok': True, 'admin': key == ADMIN_KEY})

    # ---------- 静态文件 ----------
    def _static(self, path):
        if path in ('/', ''):
            path = '/index.html'
        rel = path.lstrip('/')
        full = os.path.normpath(os.path.join(PUBLIC, rel))
        if not full.startswith(PUBLIC):
            return self._json(403, {'error': 'forbidden'})
        if not os.path.isfile(full):
            return self._json(404, {'error': 'not found'})
        ext = os.path.splitext(full)[1].lower()
        with open(full, 'rb') as f:
            data = f.read()
        self.send_response(200)
        self.send_header('Content-Type', MIME.get(ext, 'application/octet-stream'))
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-cache')
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, fmt, *args):
        print('[%s] %s' % (time.strftime('%H:%M:%S'), fmt % args))


if __name__ == '__main__':
    seed_if_empty()
    print('REF Procom 看板服务已启动： http://0.0.0.0:%d  (db=%s)' % (PORT, DB_PATH))
    print('编辑口令 %s · 日志口令 %s' % (EDIT_KEY, ADMIN_KEY))
    ThreadingHTTPServer(('0.0.0.0', PORT), Handler).serve_forever()