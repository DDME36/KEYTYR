"""Fetch single files out of the FurElise dataset.zip (47 GB on Hugging Face) with HTTP range requests, so only the
pieces we measure are downloaded. Dataset licence: CC BY-NC 4.0 (Wang et al., SIGGRAPH Asia 2024). It is used here only
to MEASURE how pianists move (ruler numbers); neither the data nor anything trained on it goes into this project.

  python -I fetch_for_elise.py list                 -> writes <out>/index.txt (name, size)
  python -I fetch_for_elise.py get <substring>...   -> extracts entries whose name contains every substring
"""
import sys, urllib.request, zipfile, io, os

URL = 'https://huggingface.co/datasets/rcwang/for_elise/resolve/main/dataset.zip'
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'external', 'for_elise')


class HttpFile(io.RawIOBase):
    def __init__(self, url):
        self.url, self.pos = url, 0
        r = urllib.request.urlopen(urllib.request.Request(url, method='HEAD'))
        self.url = r.geturl(); self.size = int(r.headers['Content-Length'])
    def seekable(self): return True
    def readable(self): return True
    def tell(self): return self.pos
    def seek(self, off, whence=0):
        self.pos = off if whence == 0 else self.pos + off if whence == 1 else self.size + off
        return self.pos
    def read(self, n=-1):
        if n < 0: n = self.size - self.pos
        if n == 0 or self.pos >= self.size: return b''
        end = min(self.size, self.pos + n) - 1
        r = urllib.request.urlopen(urllib.request.Request(self.url, headers={'Range': f'bytes={self.pos}-{end}'}))
        b = r.read(); self.pos += len(b); return b
    def readinto(self, buf):
        b = self.read(len(buf)); buf[:len(b)] = b; return len(b)


if __name__ == '__main__':
    z = zipfile.ZipFile(io.BufferedReader(HttpFile(URL), 1 << 20))
    os.makedirs(OUT, exist_ok=True)
    if sys.argv[1] == 'list':
        with open(os.path.join(OUT, 'index.txt'), 'w', encoding='utf-8') as f:
            for i in z.infolist(): f.write(f'{i.file_size}\t{i.compress_size}\t{i.filename}\n')
        print(len(z.infolist()), 'entries')
    else:
        for i in z.infolist():
            if not i.is_dir() and all(s in i.filename for s in sys.argv[2:]):
                dst = os.path.normpath(os.path.join(OUT, i.filename))
                assert dst.startswith(os.path.normpath(OUT)), i.filename      # no path escape
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with z.open(i) as src, open(dst, 'wb') as f:
                    while (b := src.read(1 << 22)): f.write(b)
                print('got', i.filename, i.file_size, flush=True)
