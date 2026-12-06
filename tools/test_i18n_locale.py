#!/usr/bin/env python3
"""Regression: the language preference cookie is sent once per response.

piratebox_get_locale() is called for every translated string. Before the
per-request cache it re-sent Set-Cookie on each call, so a Spanish first visit
(Accept-Language: es) or a ?lang=es click produced hundreds of headers and nginx
answered 502 ("upstream sent too big header"). This runs the real pages under
PHP's built-in server and counts the headers.
"""
import os, socket, subprocess, sys, time, unittest, urllib.request

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'var', 'www', 'html', 'public')


def free_port():
    s = socket.socket(); s.bind(('127.0.0.1', 0)); p = s.getsockname()[1]; s.close(); return p


class LocaleCookie(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.port = free_port()
        cls.srv = subprocess.Popen(['php', '-S', '127.0.0.1:%d' % cls.port, '-t', ROOT],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(50):
            try:
                socket.create_connection(('127.0.0.1', cls.port), 0.2).close(); break
            except OSError:
                time.sleep(0.1)

    @classmethod
    def tearDownClass(cls):
        cls.srv.terminate(); cls.srv.wait(5)

    def fetch(self, path, headers=None):
        req = urllib.request.Request('http://127.0.0.1:%d%s' % (self.port, path), headers=headers or {})
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read().decode('utf-8', 'replace')
            cookies = [v for k, v in r.getheaders() if k.lower() == 'set-cookie' and v.startswith('piratebox_lang=')]
            return body, cookies

    def test_explicit_choice_sets_cookie_once(self):
        body, cookies = self.fetch('/help.php?lang=es')
        self.assertEqual(len(cookies), 1, cookies[:3])
        self.assertIn('lang="es"', body)

    def test_accept_language_first_visit_sets_cookie_once(self):
        body, cookies = self.fetch('/help.php', {'Accept-Language': 'es-MX,es;q=0.9'})
        self.assertEqual(len(cookies), 1, cookies[:3])
        self.assertIn('lang="es"', body)

    def test_cookie_holder_gets_no_new_cookie(self):
        body, cookies = self.fetch('/help.php', {'Cookie': 'piratebox_lang=es'})
        self.assertEqual(cookies, [])
        self.assertIn('lang="es"', body)

    def test_english_default_sets_no_cookie(self):
        body, cookies = self.fetch('/help.php')
        self.assertEqual(cookies, [])
        self.assertIn('lang="en"', body)


if __name__ == '__main__':
    unittest.main(verbosity=1)
