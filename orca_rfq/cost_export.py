"""Application-side XLSX export of saved costing evidence; no spreadsheet execution."""
from datetime import date
from decimal import Decimal, InvalidOperation
from io import BytesIO
import re

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

NUMERIC_INPUTS={'quantity','price','price_basis_quantity','fx_to_inr','freight_inr',
    'packing_inr','tooling_inr','other_inr','customs_value_inr','duty_percent',
    'import_tax_base_inr','import_tax_percent','sell_percent','output_gst_percent','moq'}
NUMERIC_RESULTS={'quantity','goods_total','duty_total','import_tax_cash','recoverable_import_tax',
    'landed_total','landed_per_unit','procurement_cash_outlay','selling_total_ex_tax',
    'selling_per_unit_ex_tax','output_gst_total','customer_total_incl_tax','gross_profit_total'}


def text_cell(cell,value):
    # Explicit strings prevent source values from becoming formulas or hyperlinks.
    text='; '.join(str(x) for x in value) if isinstance(value,list) else str(value)
    cell.value=re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]','',text)[:32767]
    cell.data_type='s'


def costing_workbook(record,line,rfq):
    """Export a saved snapshot, preserving exact Decimal text beyond Excel precision."""
    book=Workbook();sheet=book.active;sheet.title='Costing'
    sheet.sheet_view.showGridLines=False
    sheet.merge_cells('A1:C1');sheet['A1']='RFQ — Draft costing'
    sheet['A1'].font=Font(name='Calibri',size=20,bold=True,color='FFFFFF')
    sheet['A1'].fill=PatternFill('solid',fgColor='163747');sheet.row_dimensions[1].height=34
    sheet.merge_cells('A2:C2')
    sheet['A2']='Saved snapshot. Editing this file does not update the application or approve a quotation.'
    sheet['A2'].alignment=Alignment(wrap_text=True,vertical='top');sheet.row_dimensions[2].height=32
    sheet.append(['Section','Field','Value'])
    for cell in sheet[3]:
        cell.font=Font(bold=True,color='FFFFFF');cell.fill=PatternFill('solid',fgColor='078495')
    metadata={'status':'DRAFT — STALE' if record.line_revision!=line.revision else 'DRAFT',
        'rfq_reference':rfq.customer_reference,'rfq_id':rfq.id,'part_number':line.fields.get('requested_part_number',''),
        'costing_id':record.id,'saved_at':record.created_at,'saved_line_revision':record.line_revision,
        'current_line_revision':line.revision,'sending_enabled':False}
    rows=[('Record',k,v) for k,v in metadata.items()]
    rows += [('Result',k,v) for k,v in record.results.items()]
    rows += [('Input',k,v) for k,v in record.inputs.items()]
    for section,key,value in rows:
        row=sheet.max_row+1;sheet.cell(row,1,section);sheet.cell(row,2,key.replace('_',' '))
        cell=sheet.cell(row,3)
        numeric=key in (NUMERIC_INPUTS if section=='Input' else NUMERIC_RESULTS if section=='Result' else set())
        if value is None: text_cell(cell,'Not supplied')
        elif isinstance(value,(bool,int)): cell.value=value
        elif key=='fx_date':
            try: cell.value=date.fromisoformat(str(value));cell.number_format='dd mmm yyyy'
            except ValueError: text_cell(cell,value)
        elif numeric:
            try:
                number=Decimal(str(value))
                # Excel numbers retain only 15 significant digits. Never silently round large values.
                if not number.is_finite() or len(number.normalize().as_tuple().digits)>15:
                    text_cell(cell,value)
                else:
                    cell.value=number;cell.number_format='#,##0.00##########'
            except InvalidOperation: text_cell(cell,value)
        else: text_cell(cell,value)
        for c in sheet[row]:
            c.alignment=Alignment(vertical='top',wrap_text=True)
            c.font=Font(name='Calibri',size=11,color='172E40')
            if row%2==0: c.fill=PatternFill('solid',fgColor='EFF5F7')
        if key in ('warnings','saved_at'): sheet.row_dimensions[row].height=44
        if key in ('landed_total','selling_total_ex_tax','customer_total_incl_tax','status'):
            for c in sheet[row]: c.font=Font(name='Calibri',size=11,bold=True,color='163747')
    sheet.column_dimensions['A'].width=13;sheet.column_dimensions['B'].width=35;sheet.column_dimensions['C'].width=78
    sheet.freeze_panes='C4';sheet.auto_filter.ref=f'A3:C{sheet.max_row}'
    sheet.print_title_rows='1:3';sheet.print_options.horizontalCentered=True
    sheet.sheet_properties.pageSetUpPr.fitToPage=True
    sheet.page_setup.orientation='portrait';sheet.page_setup.paperSize=sheet.PAPERSIZE_A4
    sheet.page_setup.fitToWidth=1;sheet.page_setup.fitToHeight=0
    sheet.print_area=f'A1:C{sheet.max_row}'
    stream=BytesIO();book.save(stream);book.close();return stream.getvalue()
