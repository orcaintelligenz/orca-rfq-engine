"""Conservative commercial-field extraction. Source text never grants approval."""
import csv
from itertools import islice
from email import policy
from email.parser import BytesParser
from io import BytesIO,StringIO
from zipfile import ZipFile
from .extract import safe_name

ALIASES={'part number':'part_number','part no':'part_number','quoted part number':'part_number',
    'price':'price','unit price':'price','price basis quantity':'price_basis_quantity',
    'price per quantity':'price_basis_quantity','currency':'currency','uom':'uom','unit of measure':'uom',
    'moq':'moq','minimum order quantity':'moq','lead time days':'lead_time_days',
    'lead time in days':'lead_time_days','valid until':'valid_until','validity date':'valid_until',
    'incoterm':'incoterm','delivery basis':'incoterm','payment terms':'payment_terms',
    'stock quantity':'stock_quantity','quote date':'quote_date'}
COMMERCIAL=set(ALIASES.values())-{'part_number'}


def key(value): return ALIASES.get(str(value or '').strip().lower().replace('_',' '))


def clean(value):
    text=str(value).strip() if value is not None else ''
    if len(text)>500 or text.startswith('='): raise ValueError('Long or formula-like quote field needs manual review')
    return text


def put(result,name,value):
    if name in result: raise ValueError('Duplicate commercial field; choose the intended offer manually')
    result[name]=clean(value)


def table_quote(rows,part):
    if len(rows)>1000 or any(len(row)>50 for row in rows): raise ValueError('Quote table exceeds pilot limits')
    nonempty=[r for r in rows if any(v not in (None,'') for v in r)]
    if not nonempty: return {}
    first_keys=[key(value) for value in nonempty[0]]
    wide_header='price' in first_keys and sum(value is not None for value in first_keys)>=2
    if not wide_header and any(key(r[0]) for r in nonempty if r) and all(len(r)<=2 for r in nonempty):
        result={}
        for row in nonempty:
            name=key(row[0])
            if name: put(result,name,row[1] if len(row)>1 else '')
        return result
    for index,row in enumerate(rows[:10]):
        mapping={i:key(value) for i,value in enumerate(row) if key(value)}
        if 'price' not in mapping.values(): continue
        if len(set(mapping.values()))!=len(mapping): raise ValueError('Duplicate quote columns need manual mapping')
        candidates=[]
        for cells in rows[index+1:]:
            if not any(v not in (None,'') for v in cells): continue
            result={name:clean(cells[col] if col<len(cells) else '') for col,name in mapping.items()}
            if 'part_number' in result and result['part_number']!=part: continue
            candidates.append(result)
        if len(candidates)!=1: raise ValueError('Need one explicit matching part/offer row; review the original quotation')
        return candidates[0]
    return {}


def structured(raw,name,part):
    suffix=name.lower().rsplit('.',1)[-1]
    if suffix=='txt':
        result={}
        for line in StringIO(raw.decode('utf-8-sig')):
            label,separator,value=line.partition(':');field=key(label) if separator else None
            if field: put(result,field,value)
        return result
    if suffix in ('csv','tsv'):
        reader=csv.reader(StringIO(raw.decode('utf-8-sig')),delimiter='\t' if suffix=='tsv' else ',')
        return table_quote(list(islice(reader,1001)),part)
    if suffix=='xlsx':
        with ZipFile(BytesIO(raw)) as archive:
            if sum(i.file_size for i in archive.infolist())>50*1024*1024: raise ValueError('Quote workbook decompression limit exceeded')
        from openpyxl import load_workbook
        book=load_workbook(BytesIO(raw),read_only=True,data_only=False,keep_links=False)
        try:
            if len(book.worksheets)>10: raise ValueError('Too many quote worksheets')
            matches=[]
            for sheet in book.worksheets:
                if sheet.max_row>1000 or sheet.max_column>50: raise ValueError('Quote worksheet exceeds pilot limits')
                result=table_quote(list(sheet.iter_rows(values_only=True)),part)
                if any(f in result for f in COMMERCIAL): matches.append(result)
            if len(matches)>1: raise ValueError('Multiple quote worksheets need manual review')
            return matches[0] if matches else {}
        finally: book.close()
    return {}


def prepare_quote(raw,name):
    """Decode MIME/workbooks once; selection by exact part happens separately."""
    result={'fields':{},'declared_part_number':None,'warnings':[],'attachments':[],'email_from':''}
    sources=[]
    def read(data,filename):
        try:
            suffix=filename.lower().rsplit('.',1)[-1]
            if suffix in ('csv','tsv'):
                rows=list(islice(csv.reader(StringIO(data.decode('utf-8-sig')),delimiter='\t' if suffix=='tsv' else ','),1001))
                sources.append(('table',rows,filename))
            elif suffix=='xlsx':
                with ZipFile(BytesIO(data)) as archive:
                    if sum(i.file_size for i in archive.infolist())>50*1024*1024:raise ValueError('Decompression limit')
                from openpyxl import load_workbook
                book=load_workbook(BytesIO(data),read_only=True,data_only=False,keep_links=False)
                try:
                    if len(book.worksheets)>10:raise ValueError('Too many worksheets')
                    tables=[]
                    for sheet in book.worksheets:
                        if sheet.max_row>1000 or sheet.max_column>50:raise ValueError('Worksheet limit')
                        tables.append(('table',list(sheet.iter_rows(values_only=True)),filename))
                    sources.extend(tables)
                finally:book.close()
            else:
                fields=structured(data,filename,None)
                if fields:sources.append(('fields',fields,filename))
        except Exception:
            result['warnings'].append('Structured fields in '+filename+' need manual mapping; original retained')
    if name.lower().endswith('.eml'):
        message=BytesParser(policy=policy.default).parsebytes(raw)
        result['email_from']=str(message.get('From',''))[:500]
        plain=message.get_body(preferencelist=('plain',))
        if plain:
            try: read(plain.get_content().encode('utf-8'),'email-body.txt')
            except Exception: result['warnings'].append('Email body needs manual review')
        total=0
        for index,attachment in enumerate(message.iter_attachments(),1):
            if index>20: raise ValueError('Reply has more than 20 attachments; split for review')
            data=attachment.get_payload(decode=True)
            if data is None:
                result['warnings'].append('Nested email or multipart attachment is retained inside the original email; review manually')
                continue
            total+=len(data)
            if total>20*1024*1024: raise ValueError('Reply attachments exceed pilot limit')
            filename=safe_name(attachment.get_filename() or f'attachment-{index}.bin')
            result['attachments'].append({'name':f'attachment-{index:02d}--{filename}','data':data})
            if attachment.get_content_disposition()!='inline': read(data,filename)
    else: read(raw,name)
    result['_sources']=sources
    return result


def select_quote(prepared,part):
    result={k:(list(v) if isinstance(v,list) else v) for k,v in prepared.items() if k!='_sources'}
    candidates=[]
    for kind,value,filename in prepared['_sources']:
        try:
            fields=table_quote(value,part) if kind=='table' else value
            if any(k in fields for k in COMMERCIAL):candidates.append(fields)
        except Exception:
            result['warnings'].append('Structured fields in '+filename+' need manual mapping; original retained')
    if len(candidates)==1:
        parsed=candidates[0];result['declared_part_number']=parsed.get('part_number') or None
        result['fields']={k:v for k,v in parsed.items() if k in COMMERCIAL and v}
        if result['declared_part_number'] and result['declared_part_number']!=part:
            result['warnings'].append('The quotation names a different part; it cannot be recorded against this line')
    elif len(candidates)>1: result['warnings'].append('Multiple body/attachment offers found; choose values from the original manually')
    if not result['fields']: result['warnings'].append('No unambiguous structured quote fields found; enter reviewed values from the original')
    return result


def parse_quote(raw,name,part):
    return select_quote(prepare_quote(raw,name),part)
