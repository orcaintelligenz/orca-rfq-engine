"""Retain embedded workbook objects, with sheet anchors as review candidates."""
from io import BytesIO
from pathlib import PurePosixPath
from posixpath import dirname,normpath,join
from xml.etree import ElementTree as ET
from .extract import MAX_DRAWING,MAX_UPLOAD

NS={'s':'http://schemas.openxmlformats.org/spreadsheetml/2006/main',
    'r':'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}


def relations(archive,path):
    relpath=join(dirname(path),'_rels',PurePosixPath(path).name+'.rels')
    if relpath not in archive.namelist(): return {}
    root=ET.fromstring(archive.read(relpath))
    return {item.get('Id'):normpath(join(dirname(path),item.get('Target','').lstrip('/')))
            if not item.get('Target','').startswith('/') else item.get('Target','').lstrip('/')
            for item in root if item.get('TargetMode')!='External'}


def workbook_drawings(archive):
    """Never execute embedded OLE content or assume its anchor is approval."""
    candidates={}
    book=ET.fromstring(archive.read('xl/workbook.xml'))
    bookrels=relations(archive,'xl/workbook.xml')
    for sheet in book.findall('s:sheets/s:sheet',NS):
        path=bookrels.get(sheet.get('{'+NS['r']+'}id'))
        if not path or path not in archive.namelist(): continue
        sheetrels=relations(archive,path)
        for obj in ET.fromstring(archive.read(path)).findall('.//s:oleObject',NS):
            target=sheetrels.get(obj.get('{'+NS['r']+'}id'))
            if not target: continue
            # Spreadsheet anchors use a zero-based sheet row. A candidate still
            # needs the operator to check the object against the item.
            row=next((e.text for e in obj.iter() if e.tag.endswith('}row')),None)
            if row is not None and row.isdecimal():
                candidates.setdefault(target,[]).append(f'{sheet.get("name")}!row {int(row)+1}')
    result=[]
    for name in archive.namelist():
        if not name.startswith('xl/embeddings/') or name.endswith('/'): continue
        if len(result)>=100: raise ValueError('Workbook contains too many embedded objects')
        info=archive.getinfo(name)
        if info.file_size>MAX_DRAWING: raise ValueError('Embedded drawing exceeds the 5 MB review limit')
        raw=archive.read(name);pdf=raw if raw.startswith(b'%PDF-') else None
        if pdf is None and raw.startswith(bytes.fromhex('D0CF11E0A1B11AE1')):
            try:
                import olefile
            except ImportError as exc:
                raise ValueError('Embedded OLE evidence requires olefile') from exc
            with olefile.OleFileIO(BytesIO(raw)) as obj:
                for stream in obj.listdir():
                    if stream[-1]=='CONTENTS':
                        content=obj.openstream(stream).read(MAX_DRAWING+1)
                        if len(content)>MAX_DRAWING: raise ValueError('Embedded drawing exceeds the 5 MB review limit')
                        if content.startswith(b'%PDF-'): pdf=content
        content=pdf if pdf is not None else raw
        if sum(len(item['data']) for item in result)+len(content)>MAX_UPLOAD:
            raise ValueError('Total embedded evidence exceeds the 20 MB review limit')
        filename=PurePosixPath(name).name+('.pdf' if pdf is not None and not name.lower().endswith('.pdf') else '')
        result.append({'data':content,'stream':'embedded-'+filename,
                       'candidate_identifiers':candidates.get(name,[]),'kind':'drawing' if pdf is not None else 'embedded_object'})
    return result
