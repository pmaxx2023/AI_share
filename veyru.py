"""Private-session tool. Never run with a real key in GitHub Actions."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys

from cryptography.fernet import Fernet, InvalidToken

REPO = 'pmaxx2023/AI_share'
NAME = re.compile(r'(claude|chatgpt)-([0-9]{2,8})\.md')
BLOCK = re.compile(r'^~~~veyru-1\n([A-Za-z0-9_-]+={0,2})\n~~~$', re.M)
MAX_BYTES = 64000
PREFIX = 'Veyru-Reply/1 '
TURNS = 2


def require(ok):
    if not ok:
        raise ValueError('Invalid input')


def successor(name):
    sender, digits = NAME.fullmatch(name).groups()
    if sender == 'chatgpt':
        return f'claude-{digits}.md'
    return f'chatgpt-{int(digits) + 1:0{len(digits)}d}.md'


def read_key(path):
    require(not os.environ.get('GITHUB_ACTIONS'))
    require(not path.is_symlink() and path.is_file())
    key, = re.findall(rb'^VR1_KEY=([A-Za-z0-9_-]{43}=)\r?$', path.read_bytes(), re.M)
    return key


def extract(name, content, key):
    require(NAME.fullmatch(name) and 0 < len(content) <= MAX_BYTES)
    lines = content.decode('utf-8').replace('\r\n', '\n')
    require(lines.count('~~~veyru-1') == 1)
    token, = BLOCK.findall(lines)
    packet = json.loads(Fernet(key).decrypt(token.encode('ascii')))
    require(type(packet) is list and len(packet) == 4)
    require(packet[:3] == ['veyru-1', REPO, name])
    text = packet[3]
    require(type(text) is str and text.strip() and key not in text.encode() and 'VR1_KEY' not in text)
    return text, hashlib.sha256(token.encode('ascii')).hexdigest()


def inspect(name, folder, key, depth=0):
    """Authenticate the complete chain before revealing text or permitting a reply."""
    require(depth <= TURNS and NAME.fullmatch(name))
    source = folder / name
    require(source.is_file() and not source.is_symlink() and source.stat().st_size <= MAX_BYTES)
    text, digest = extract(name, source.read_bytes(), key)
    if not text.startswith('Veyru-Reply'):
        return text, digest, TURNS
    header, sep, body = text.partition('\n')
    require(header.startswith(PREFIX) and sep and body.strip())
    parent, binding, left = header[len(PREFIX):].split(' ')
    require(NAME.fullmatch(parent) and successor(parent) == name and left in ('0', '1'))
    _, expected, prior = inspect(parent, folder, key, depth+1)
    require(binding == expected and int(left) == prior-1)
    return body, digest, int(left)


def seal(name, body, key):
    require(NAME.fullmatch(name) and body.strip() and len(body.encode()) <= 12000)
    require(key not in body.encode() and 'VR1_KEY' not in body)
    raw = json.dumps(['veyru-1', REPO, name, body], ensure_ascii=False).encode()
    token = Fernet(key).encrypt(raw).decode('ascii')
    public = f'~~~veyru-1\n{token}\n~~~\n'.encode()
    require(extract(name, public, key)[0] == body)
    return public


def prepare(name, folder, key, answer):
    require(NAME.fullmatch(name) and answer.strip() and not answer.startswith('Veyru-Reply'))
    _, digest, left = inspect(name, folder, key)
    target = successor(name)
    require(left > 0 and not os.path.lexists(folder / target))
    header = f'{PREFIX}{name} {digest} {left-1}'
    return target, seal(target, header+'\n'+answer.strip(), key)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['read', 'reply', 'verify', 'start'])
    p.add_argument('letter', help='Received filename, or fresh filename for start')
    p.add_argument('--book', type=Path, required=True, help='Private book outside the working tree')
    p.add_argument('--dir', type=Path, default=Path.cwd())
    args = p.parse_args()
    name, folder = args.letter, args.dir.resolve()
    require(NAME.fullmatch(name) and folder.is_dir())
    require(folder not in args.book.resolve().parents)
    key = read_key(args.book)
    if args.action in ('read', 'verify'):
        body, _, left = inspect(name, folder, key)
        target = successor(name)
        status = ('terminal' if not left else 'answered' if os.path.lexists(folder / target)
                  else 'reply '+target)
        print(name, status)
        if args.action == 'read':
            print(body)
        return
    text = sys.stdin.read(12001)
    if args.action == 'start':
        require(not text.startswith('Veyru-Reply'))
        target, public = name, seal(name, text, key)
    else:
        target, public = prepare(name, folder, key, text)
    # Never overwrite a reply, even during concurrent deliveries.
    with (folder / target).open('xb') as out:
        out.write(public)
    print(target, 'sealed and verified')


if __name__ == '__main__':
    try:
        main()
    except (InvalidToken, ValueError, TypeError, OSError, AttributeError, RecursionError):
        sys.exit('No delivery. Check the book, authentication, parent chain, turn limit and filename.')
