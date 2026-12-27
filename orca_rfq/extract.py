"""Filename normalization and passive embedded document evidence."""
from hashlib import sha256
from io import BytesIO
from pathlib import PurePosixPath
from pypdf import PdfReader
MAX_UPLOAD=20*1024*1024
MAX_DRAWING=5*1024*1024
def safe_name(name): return PurePosixPath(name.replace('\\','/')).name[:180] or 'source.xls'

def embedded_xls_drawings(data):
    try:
        import olefile
    except ImportError as exc:
        raise ValueError('Legacy XLS embedded evidence requires olefile') from exc
    drawings=[]
    try:
        with olefile.OleFileIO(BytesIO(data)) as container:
            for stream in container.listdir():
                if stream[-1]!='CONTENTS': continue
                raw=container.openstream(stream).read(MAX_DRAWING+1)
                if not raw.startswith(b'%PDF-'): continue
                if len(raw)>MAX_DRAWING: raise ValueError('Embedded drawing exceeds pilot safety limit')
                reader=PdfReader(BytesIO(raw))
                if reader.is_encrypted or len(reader.pages)>30: raise ValueError('Embedded drawing needs manual processing')
                identifiers=[]
                drawings.append({'data':raw,'sha256':sha256(raw).hexdigest(),'stream':'/'.join(stream),
                    'candidate_identifiers':identifiers,'pages':len(reader.pages)})
                if len(drawings)>100: raise ValueError('Too many embedded drawings for this pilot')
    except ValueError: raise
    except Exception as exc: raise ValueError('Embedded drawing extraction failed; source not imported partially') from exc
    return drawings
