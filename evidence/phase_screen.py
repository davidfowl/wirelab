"""Supplementary bibliographic screen for resource lifetime requirements."""
from inventory import DIGEST
from switch_screen import collect
from pathlib import Path
import hashlib,io,sys,zipfile
RULES={
    'slow-name':r'\bslow[ -]?loris\b',
    'slow-http':r'\bslow(?:ly)?[ -]+(?:HTTP(?:S|/1[.]1)?|requests?|headers?)\b',
    'slow-fields':r'\bheaders? (?:very )?slowly\b',
    'delayed-request':r'\bdelayed requests? submission\b',
    'read-timeout':r'\b(?:request|header|headers|request[ -]body|request[ -]headers?)[ -]?(?:read[ -]?)?timeouts?\b'
}
if __name__=='__main__':
    path=Path(sys.argv[1])
    with path.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=DIGEST: raise ValueError('unexpected archive hash')
    with zipfile.ZipFile(path) as z:
        with io.BytesIO(z.read('cves.zip')) as data,zipfile.ZipFile(data) as archive:
            collect(archive,RULES,'phase-screen.json')
