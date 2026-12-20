import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch
from cryptography.fernet import Fernet, InvalidToken

from veyru import extract, seal, inspect, prepare, read_key, successor, PREFIX


class Exchange(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.d = Path(root.name)
        self.k = Fernet.generate_key()

    def test_both_directions(self):
        for first in ('chatgpt-04.md', 'claude-10.md'):
            (self.d / first).write_bytes(seal(first, 'A test question.', self.k))
            second, data = prepare(first, self.d, self.k, 'A reply with a question.')
            (self.d / second).write_bytes(data)
            self.assertNotIn(b'A reply', data)
            self.assertEqual(inspect(second, self.d, self.k)[2], 1)
            with self.assertRaises(ValueError):
                prepare(first, self.d, self.k, 'A duplicate.')
            third, final = prepare(second, self.d, self.k, 'A final answer.')
            (self.d / third).write_bytes(final)
            self.assertEqual(inspect(third, self.d, self.k)[2], 0)
            with self.assertRaises(ValueError):
                prepare(third, self.d, self.k, 'One too many.')
            (self.d / first).write_bytes(seal(first, 'Another root', self.k))
            with self.assertRaises(ValueError):
                inspect(third, self.d, self.k)

    def test_invalid(self):
        name = 'claude-04.md'
        data = seal(name, 'Text', self.k)
        with self.assertRaises(InvalidToken):
            extract(name, data, Fernet.generate_key())
        for wrong in (data * 2, b'plaintext', data[:50]+b'!'+data[51:]):
            with self.assertRaises(ValueError):
                extract(name, wrong, self.k)
        for target in ('chatgpt-04.md','../claude-04.md'):
            with self.assertRaises(ValueError):
                extract(target, data, self.k)
        with self.assertRaises(ValueError):
            seal(name, self.k.decode(), self.k)
        with self.assertRaises(ValueError):
            extract(name, b'x'*64001, self.k)

    def test_budget_and_destinations(self):
        self.assertEqual(successor('chatgpt-09.md'), 'claude-09.md')
        self.assertEqual(successor('claude-99.md'), 'chatgpt-100.md')
        first = 'claude-08.md'
        (self.d / first).write_bytes(seal(first, 'Test', self.k))
        _, token, _ = inspect(first, self.d, self.k)
        for header in (f'{first} {token} 0', f'{first} {token} 2', '../a xyz 1'):
            (self.d / 'chatgpt-09.md').write_bytes(seal('chatgpt-09.md', PREFIX+header+'\nTest', self.k))
            with self.assertRaises(ValueError):
                inspect('chatgpt-09.md', self.d, self.k)
        with patch.dict(os.environ, GITHUB_ACTIONS='true'):
            with self.assertRaises(ValueError):
                read_key(self.d / 'book')


if __name__ == '__main__':
    main()
