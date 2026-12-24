"""Published advisory bibliography for interim responses and expectations."""
from pathlib import Path
from inventory import DIGEST
from switch_screen import collect
import hashlib,io,sys,zipfile
RULES={
    'continue':r'\b100[\s-]+continue\b',
    'expect-field':r'\bexpect[\x22\x27`]?(?: HTTP)? (?:field|header)s?\b',
    'early-hints':r'\b103[\s-]+early hints\b',
    'interim':r'\b(?:1xx|interim|informational|provisional)[ -]+(?:HTTP(?:/1[.]1)?[ -]+)?responses?\b',
    'status-class':r'\b(?:HTTP[ -]+)?1xx[ -]+(?:status|codes?)\b',
}
if __name__=='__main__':
    source=Path(sys.argv[1])
    with source.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=DIGEST: raise ValueError('archive mismatch')
    with zipfile.ZipFile(source) as outer:
        with io.BytesIO(outer.read('cves.zip')) as data,zipfile.ZipFile(data) as archive:
            collect(archive,RULES,Path(__file__).resolve().with_name('interim-screen.json'))
