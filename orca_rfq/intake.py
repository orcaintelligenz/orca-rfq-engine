"""Conservative intake adapters. Documents are evidence, never executable instructions."""
from email import policy
from email.parser import BytesParser
from hashlib import sha256
from io import BytesIO, StringIO
import csv
import re
from zipfile import ZipFile, BadZipFile
from pypdf import PdfReader
from .extract import safe_name, MAX_UPLOAD
from .domain import category_candidate
from .domain import CATEGORIES

HEADERS={'part number':'requested_part_number','part no':'requested_part_number','part no.':'requested_part_number',
         'description':'description','drawing number':'drawing_number','drawing no':'drawing_number',
         'immediate quantity':'immediate_quantity','annual quantity':'annual_quantity','quantity':'immediate_quantity',
         'uom':'uom','unit':'uom','material':'material','finish':'finish','plating':'finish','standard':'standard',
         'product group':'product_group','thread specification':'thread_specification','dimensions':'dimensions',
         'grip range':'grip_range','drawing revision':'drawing_revision','moq':'source_moq'}
HEADERS.update({'internal part no':'requested_part_number','internal part number':'requested_part_number',
    'full part description':'description','part description':'description','immediate qty':'immediate_quantity',
    'annual qty':'annual_quantity','qty':'immediate_quantity','size':'dimensions',
    'head type':'head_type','drive type':'drive_type','target currency':'target_currency'})

def normalized_header(value):
    return ' '.join(str(value or '').replace('_',' ').strip().lower().split()).rstrip(' .')

HEADERS.update({
    'product subcategory':'product_subcategory','monthly quantity':'monthly_quantity','monthly volume':'monthly_quantity',
    '3d model available':'model_3d_available','attached to crm':'crm_attached','target price per unit':'target_price',
    'customer part number':'customer_part_number', 'product subgroup':'product_subgroup',
    'drawing available':'drawing_available', 'drawing available?':'drawing_available',
    'dimensional specific requirments':'dimensions',
    'customer specific requirment in terms of packing and logistics':'packing_requirements',
    'weight per piece (kg)':'weight_per_piece_kg', 'required date':'required_date',
    'sample available':'sample_available', 'remarks':'internal_remark',
})

def source_value(value,key):
    if value in (None,''): return None
    text=str(value).strip()
    if isinstance(value,float) and value.is_integer(): text=str(int(value))
    if key in ('immediate_quantity','annual_quantity','source_moq'):
        # Only accept explicit groups of thousands; a decimal comma is ambiguous.
        if re.fullmatch(r'[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?',text): text=text.replace(',','')
    return text

# Only explicit source labels are normalized. No technical dimensions or thread
# specifications are inferred from a free-text description.
CATEGORY_LABELS={'bolt':'bolts_screws','bolts':'bolts_screws','screw':'bolts_screws',
                 'screws':'bolts_screws','bolts/screws':'bolts_screws','nut':'nuts',
                 'rivet':'rivets','rivet nut':'rivet_nuts','rivet nuts':'rivet_nuts',
                 'washer':'washers','insert':'inserts'}

def normalize_category(fields):
    value=fields.get('product_group')
    if value:
        fields['product_group_source']=value
        key=CATEGORY_LABELS.get(value.strip().lower(),value.strip().lower())
        code=key.replace(' ','_')
        fields['product_group']=code if code in CATEGORIES else key
    return fields

def labelled_text_lines(text):
    """Read explicit Item N / Label: value blocks, never prose instructions."""
    numbered=list(enumerate(text.splitlines(),1))
    starts=[i for i,(_,s) in enumerate(numbered) if re.fullmatch(r'\s*Item\s+\d+\s*',s,re.I)]
    if not starts: return []
    if len(starts)>2000: raise ValueError('Text exceeds 2,000 pilot items')
    result=[]
    for i,start in enumerate(starts):
        fields=base_line(numbered[start][0],'TXT');seen=set()
        end=starts[i+1] if i+1<len(starts) else len(numbered)
        for row,text_line in numbered[start+1:end]:
            label,separator,value=text_line.partition(':')
            key=HEADERS.get(normalized_header(label)) if separator else None
            if not key: continue
            if key in seen: raise ValueError('Duplicate labelled field; manual mapping required')
            seen.add(key);value=value.strip()
            if value.startswith('='): raise ValueError('Formula-like labelled value requires review')
            fields[key]=source_value(value,key);fields['evidence'][key]=f'TXT!line {row}'
        if not fields['requested_part_number'] or not fields['description']:
            raise ValueError('Each Item block needs explicit Part number and Description')
        result.append(normalize_category(fields))
    return result

def document_hold(description,pointer,row=1,error=None):
    fields=base_line(row)
    fields.update(description=description[:50000],document_only=True,evidence={'description':pointer})
    if error: fields['evidence']['extraction_issue']=str(error)[:500]
    return fields

def base_line(row=1,sheet='Document'):
    return dict(source_row=row,source_sheet=sheet,requested_part_number='',description='',drawing_number='',
        source_moq=None,immediate_quantity=None,annual_quantity=None,uom=None,product_group=None,
        category_candidate=None,material=None,finish=None,standard=None,drawing_revision=None,
        drawing_reviewed=False,thread_specification=None,dimensions=None,grip_range=None,
        target_price=None,supplier_offer_price=None,evidence={})

def table_lines(rows,sheet,preview=None):
    if not rows: raise ValueError('Empty table')
    if len(rows)>2001: raise ValueError('Table exceeds 2,000 pilot lines; split before intake')
    header=None;mapping=None
    for index,cells in enumerate(rows[:20]):
        mapped={i:HEADERS.get(normalized_header(v)) for i,v in enumerate(cells)}
        mapped={i:v for i,v in mapped.items() if v}
        if 'requested_part_number' in mapped.values() and 'description' in mapped.values():
            if len(set(mapped.values()))!=len(mapped): raise ValueError('Duplicate mapped headers; manual column mapping required')
            header=index;mapping=mapped;break
    if header is None: raise ValueError('Could not identify the item columns. Use Part number (or Internal Part No) and Description (or Full Part Description) headers. Blank part numbers are retained for review.')
    labels=[str(v or '').strip() for v in rows[header]]
    if len({normalized_header(v) for v in labels if v})!=sum(bool(v) for v in labels):
        raise ValueError(f'Duplicate headers on {sheet}. Give each column a unique name.')
    result=[]
    for n,cells in enumerate(rows[header+1:],header+2):
        if not any(v not in (None,'') for v in cells): continue
        if any(v not in (None,'') and (i>=len(labels) or not labels[i]) for i,v in enumerate(cells)):
            raise ValueError(f'Missing column heading on {sheet}, row {n}. Add a heading before importing.')
        f=base_line(n,sheet)
        f['evidence']['source_row_pointer']=f'{sheet}!row {n}'
        for col,key in mapping.items():
            value=cells[col] if col<len(cells) else None
            if isinstance(value,str) and value.lstrip().startswith('='):
                # Only describe the known same-row annualisation. Never execute workbook formulas.
                from openpyxl.utils import get_column_letter
                from .domain import decimal_value
                qty=next((i for i,k in mapping.items() if k=='immediate_quantity'),None)
                expected=f'={get_column_letter(qty+1)}{n}*12' if qty is not None else ''
                if key!='annual_quantity' or not expected or value.upper().replace(' ','')!=expected:
                    raise ValueError(f'Formula in mapped source cell {sheet} row {n}; provide reviewed values')
                f['annual_formula']=value
                try:
                    amount=decimal_value(source_value(cells[qty],'immediate_quantity'),'immediate_quantity')
                    f['annual_suggestion']=format(amount*12,'f')
                except (ValueError,IndexError):
                    pass
                value=None
            f[key]=source_value(value,key)
            f['evidence'][key]=f'{sheet}!row {n}, column {col+1}'
        f['unmapped_source_columns']={str(rows[header][i]):source_value(v,'') for i,v in enumerate(cells)
            if i not in mapping and v not in (None,'') and i<len(rows[header])}
        f['category_candidate']=category_candidate(f['description'] or '')
        result.append(normalize_category(f))
    if not result: raise ValueError('No populated RFQ rows')
    if preview is not None:
        from .domain import validate_fields
        first=result[0]
        columns=[]
        for i,label in enumerate(labels):
            if not label: continue
            key=mapping.get(i)
            sample=first.get(key) if key else first['unmapped_source_columns'].get(str(rows[header][i]))
            if key=='annual_quantity' and first.get('annual_formula'):
                sample=first['annual_formula']+' (suggested '+first.get('annual_suggestion','unknown')+', confirm basis)'
            columns.append({'heading':label,'field':key,'sample':str(sample or '')[:300]})
        warnings=[{'row':line['source_row'],'message':issue['message']} for line in result
                  for issue in validate_fields(line,True)]
        preview.append({'sheet':sheet,'rows':len(result),'columns':columns,
                        'warning_count':len(warnings),'warnings':warnings[:50]})
    return result

def extract_document(data,filename,preview=None):
    if len(data)>MAX_UPLOAD: raise ValueError('File exceeds 20 MB intake limit')
    filename=safe_name(filename);suffix=filename.lower().rsplit('.',1)[-1]
    if suffix=='xls':
        import xlrd
        try: book=xlrd.open_workbook(file_contents=data,on_demand=True)
        except Exception as exc: raise ValueError('Not a readable legacy XLS workbook') from exc
        try:
            if any(sheet.nrows>2020 or sheet.ncols>150 for sheet in book.sheets()):
                raise ValueError('Workbook sheet exceeds intake limits')
            rows=[(sheet.name,[sheet.row_values(n) for n in range(sheet.nrows)]) for sheet in book.sheets()
                if sheet.nrows and sheet.ncols]
            lines=[]
            for name,values in rows:
                if len(values)>2020 or any(len(row)>150 for row in values): raise ValueError('Workbook sheet exceeds intake limits')
                for fields in table_lines(values,name):
                    if len(lines)>=2000: raise ValueError('Workbook exceeds 2,000 pilot items; split before intake')
                    fields['source_row']=len(lines)+1;lines.append(fields)
            if not lines: raise ValueError('No populated RFQ rows')
            from .extract import embedded_xls_drawings
            return {'source_filename':filename,'source_sha256':sha256(data).hexdigest(),'lines':lines,
                    'drawings':embedded_xls_drawings(data),'adapter':'mapped_xls_v1'}
        finally: book.release_resources()
    pack={'source_filename':filename,'source_sha256':sha256(data).hexdigest(),'lines':[],'drawings':[],'adapter':suffix+'_review_v1'}
    if suffix in ('csv','tsv'):
        try: text=data.decode('utf-8-sig')
        except UnicodeDecodeError as exc: raise ValueError('CSV must be UTF-8 encoded') from exc
        pack['lines']=table_lines(list(csv.reader(StringIO(text),delimiter='\t' if suffix=='tsv' else ',')),'CSV',preview)
    elif suffix=='xlsx':
        try:
            with ZipFile(BytesIO(data)) as archive:
                if sum(i.file_size for i in archive.infolist())>100*1024*1024: raise ValueError('Workbook decompression limit exceeded')
                from .workbook_evidence import workbook_drawings
                pack['drawings']=workbook_drawings(archive)
            from openpyxl import load_workbook
            book=load_workbook(BytesIO(data),read_only=True,data_only=False,keep_links=False)
            try:
                for sheet in book.worksheets:
                    if (sheet.max_row is not None and sheet.max_row>2020) or (sheet.max_column is not None and sheet.max_column>150):
                        raise ValueError('Workbook sheet exceeds intake limits')
                    # Dimensions are optional and can understate the actual data.
                    # Stream actual rows and enforce limits before retaining them.
                    sheet.reset_dimensions()
                    rows=[]
                    for index,row in enumerate(sheet.iter_rows(values_only=True),1):
                        if index>2020 or len(row)>150: raise ValueError('Workbook sheet exceeds intake limits')
                        rows.append(row)
                    if not any(any(v not in (None,'') for v in r) for r in rows): continue
                    if sheet.title.strip().lower() in ('instructions','read me','readme') and not any(
                        any(HEADERS.get(normalized_header(v)) in ('requested_part_number','description') for v in r)
                        for r in rows):
                        pack.setdefault('skipped_sheets',[]).append(sheet.title)
                        continue
                    lines=table_lines(rows,sheet.title,preview)
                    # Keep original sheet row in evidence; database ordering is unique across sheets.
                    for f in lines:
                        if len(pack['lines'])>=2000: raise ValueError('Workbook exceeds 2,000 pilot items; split before intake')
                        f['source_row']=len(pack['lines'])+1;pack['lines'].append(f)
                if not pack['lines']: raise ValueError('No populated RFQ rows')
            finally: book.close()
        except ValueError: raise
        except Exception as exc: raise ValueError('Unreadable XLSX; encrypted or unsupported workbooks need review') from exc
    elif suffix=='pdf':
        try:
            reader=PdfReader(BytesIO(data))
            if reader.is_encrypted or len(reader.pages)>100: raise ValueError('Encrypted or over-100-page PDF needs separate review')
            text='\n'.join(f'Page {n+1}:\n'+(p.extract_text() or '') for n,p in enumerate(reader.pages))
        except ValueError: raise
        except Exception as exc: raise ValueError('Unreadable PDF') from exc
        f=base_line();f['description']=text[:50000] or 'Image-only PDF: OCR and technical review required.'
        f['evidence']={'description':filename};f['document_only']=True
        pack['lines']=[f]
    elif suffix in ('png','jpg','jpeg','tif','tiff','avif'):
        signatures={'png':b'\x89PNG','jpg':b'\xff\xd8','jpeg':b'\xff\xd8','tif':(b'II*\x00',b'MM\x00*'),'tiff':(b'II*\x00',b'MM\x00*')}
        if suffix in signatures and not data.startswith(signatures[suffix]): raise ValueError('Image signature does not match file type')
        if suffix=='avif' and b'ftypavif' not in data[:32]: raise ValueError('Invalid AVIF signature')
        f=base_line();f.update(description='Image evidence: OCR and technical identification required.',document_only=True,evidence={'description':filename});pack['lines']=[f]
    elif suffix=='txt':
        try: text=data.decode('utf-8-sig')
        except UnicodeDecodeError as exc: raise ValueError('Labelled text must be UTF-8') from exc
        pack['lines']=labelled_text_lines(text) or [document_hold(text or 'Empty text: review required.',filename)]
        pack['adapter']='labelled_text_review_v1'
    elif suffix=='eml':
        message=BytesParser(policy=policy.default).parsebytes(data)
        pack['email_subject']=re.sub(r'[\x00-\x1f\x7f]+',' ',str(message.get('Subject',''))).strip()[:180]
        text=[];attachment_number=0
        for part in message.walk():
            if part.get_content_type()=='text/plain' and not part.get_filename():
                text.append(str(part.get_content())[:50000])
            if part.get_filename():
                attachment_number+=1
                raw=part.get_payload(decode=True) or b''
                if len(raw)>MAX_UPLOAD: raise ValueError('Email attachment exceeds intake limit')
                if sum(len(a['data']) for a in pack['drawings'])+len(raw)>MAX_UPLOAD: raise ValueError('Total email attachment size exceeds intake limit')
                original_name=safe_name(part.get_filename())
                pointer=f'attachment-{attachment_number:02d}--{original_name}'
                pack['drawings'].append({'data':raw,'stream':pointer,'candidate_identifiers':[]})
                if len(pack['drawings'])>30: raise ValueError('Email contains too many attachments')
                # Keep inline logos as evidence but do not invent RFQ items for them.
                if part.get_content_disposition()=='inline': continue
                extension=original_name.lower().rsplit('.',1)[-1]
                child=None
                if extension in ('csv','tsv','xlsx','xls','txt'):
                    try:
                        child=extract_document(raw,original_name)
                        extra=child['drawings']
                        if len(pack['drawings'])+len(extra)>30 or sum(len(a['data']) for a in pack['drawings']+extra)>MAX_UPLOAD:
                            raise ValueError('Derived attachment evidence exceeds pilot limits')
                    except Exception as exc:
                        # Retain bad/unsupported attachments and make the hold visible;
                        # never silently drop the entire email or guess their columns.
                        child=None
                        pack['lines'].append(document_hold('Attachment needs manual mapping: '+original_name,
                            filename+'!'+pointer,error=exc))
                    if child:
                        for drawing in child['drawings']:
                            identifiers=[filename+'!'+pointer+'!'+value if '!row ' in value else value
                                         for value in drawing['candidate_identifiers']]
                            pack['drawings'].append({**drawing,'stream':pointer+'--'+drawing['stream'],
                                                     'candidate_identifiers':identifiers})
                        for fields in child['lines']:
                            fields['source_sheet']=pointer+'!'+fields['source_sheet']
                            fields['evidence']={key:filename+'!'+pointer+'!'+str(value) for key,value in fields['evidence'].items()}
                            fields['evidence']['attachment_source']=filename+'!'+pointer
                            pack['lines'].append(fields)
                else:
                    pack['lines'].append(document_hold('Attachment retained; technical extraction/review required: '+original_name,filename+'!'+pointer))
                if len(pack['lines'])>2000: raise ValueError('Email exceeds 2,000 pilot lines')
        if not pack['lines']:
            body='\n'.join(text)
            try:
                pack['lines']=labelled_text_lines(body)
                for fields in pack['lines']:
                    fields['evidence']={key:filename+'!plain-body!'+str(value) for key,value in fields['evidence'].items()}
            except ValueError as exc:
                pack['lines']=[document_hold('Email body needs manual mapping: '+body,filename,error=exc)]
            if not pack['lines']:
                pack['lines']=[document_hold(('Subject: '+str(message.get('Subject',''))+'\n'+body),filename)]
        for index,fields in enumerate(pack['lines'],1):
            fields['source_row']=index
            fields['evidence'].update(email_from=str(message.get('From','')),message_id=str(message.get('Message-ID','')))
        pack['adapter']='eml_attachment_review_v2'
    else: raise ValueError('Supported intake: mapped XLS/XLSX/CSV/TSV, PDF, EML and images. ZIP/CAD require separate review.')
    return pack
