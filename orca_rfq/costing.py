"""Explicit, currency-aware costing. Tax rates and bases are operator inputs, not tax advice."""
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from .domain import decimal_value

D=Decimal
def money(value): return str(value.quantize(D('.01'),rounding=ROUND_HALF_UP))

def calculate_cost(payload):
    required=('quantity','price','price_basis_quantity','currency','fx_to_inr','fx_date','uom',
              'freight_inr','packing_inr','tooling_inr','other_inr','customs_value_inr',
              'duty_percent','import_tax_base_inr','import_tax_percent','recoverable_import_tax',
              'sell_percent','sell_basis','output_gst_percent')
    missing=[k for k in required if payload.get(k) is None or payload.get(k)=='']
    if missing: raise ValueError('Explicit inputs required: '+', '.join(missing))
    if not isinstance(payload['recoverable_import_tax'],bool): raise ValueError('Recoverable import tax must be true or false')
    currency=str(payload['currency']).upper()
    if currency not in ('INR','USD','EUR','GBP','JPY','CNY','TWD'): raise ValueError('Unsupported currency')
    date.fromisoformat(payload['fx_date'])
    qty=decimal_value(payload['quantity'],'quantity')
    price=decimal_value(payload['price'],'price')
    basis=decimal_value(payload['price_basis_quantity'],'price basis quantity')
    fx=decimal_value(payload['fx_to_inr'],'FX')
    if currency=='INR' and fx!=1: raise ValueError('INR to INR exchange rate must be 1')
    numeric={k:decimal_value(payload[k],k,allow_zero=True) for k in
             ('freight_inr','packing_inr','tooling_inr','other_inr','customs_value_inr','duty_percent',
              'import_tax_base_inr','import_tax_percent','sell_percent','output_gst_percent')}
    if any(numeric[k]>100 for k in ('duty_percent','import_tax_percent','output_gst_percent')):
        raise ValueError('Tax/duty percentages must be between 0 and 100')
    if payload['sell_basis'] not in ('margin','markup'): raise ValueError('Selling basis must be margin or markup')
    if payload['sell_basis']=='margin' and numeric['sell_percent']>=100: raise ValueError('Margin must be below 100%')
    moq=payload.get('moq')
    if moq not in (None,'') and qty<decimal_value(moq,'MOQ'): raise ValueError('Quantity is below supplier MOQ; negotiate or enter the actual purchase quantity')
    goods=qty*price/basis*fx
    duty=numeric['customs_value_inr']*numeric['duty_percent']/100
    import_tax=numeric['import_tax_base_inr']*numeric['import_tax_percent']/100
    additions=sum(numeric[k] for k in ('freight_inr','packing_inr','tooling_inr','other_inr'))
    landed=goods+additions+duty+(0 if payload['recoverable_import_tax'] else import_tax)
    if landed<=0: raise ValueError('Landed cost must be positive')
    factor=numeric['sell_percent']/100
    selling=landed/(1-factor) if payload['sell_basis']=='margin' else landed*(1+factor)
    output_tax=selling*numeric['output_gst_percent']/100
    warnings=['Draft calculation. Rates, customs/tax bases, FX date and charge inclusions require commercial approval.']
    if payload.get('freight_already_in_price') and numeric['freight_inr']:
        raise ValueError('Freight is marked included in price; do not add it again')
    if payload.get('packing_already_in_price') and numeric['packing_inr']:
        raise ValueError('Packing is marked included in price; do not add it again')
    return {'currency':'INR','quantity':str(qty),'uom':str(payload['uom']),
        'goods_total':money(goods),'duty_total':money(duty),'import_tax_cash':money(import_tax),
        'recoverable_import_tax':money(import_tax if payload['recoverable_import_tax'] else D(0)),
        'landed_total':money(landed),'landed_per_unit':money(landed/qty),
        'procurement_cash_outlay':money(goods+additions+duty+import_tax),
        'selling_total_ex_tax':money(selling),'selling_per_unit_ex_tax':money(selling/qty),
        'output_gst_total':money(output_tax),'customer_total_incl_tax':money(selling+output_tax),
        'gross_profit_total':money(selling-landed),'sell_basis':payload['sell_basis'],
        'fx_date':payload['fx_date'],'warnings':warnings}

def compare_offers(offers, quantity, uom, as_of):
    """Rank only technically confirmed, unexpired offers in the same currency/UOM.
    Foreign exchange and landed charges must be normalized in costing separately.
    """
    day=date.fromisoformat(as_of);qty=decimal_value(quantity,'quantity');rows=[]
    for offer in offers:
        issues=[];p=offer['payload'];unit=None
        if offer.get('supplier_eligibility')!='approved': issues.append('Supplier not approved')
        if offer.get('stale'): issues.append('Line or supplier changed after offer was recorded; reconfirm technical/commercial applicability')
        issues.extend('RFQ line hold: '+item['message'] for item in offer.get('line_review_issues',[]))
        for field in ('price','price_basis_quantity','currency','uom','valid_until','lead_time_days','moq','incoterm','payment_terms'):
            if p.get(field) in (None,''): issues.append('Missing '+field)
        if p.get('technical_confirmed') is not True: issues.append('Technical equivalence not confirmed')
        if p.get('uom')!=uom: issues.append('Unit of measure differs')
        try:
            if date.fromisoformat(p.get('valid_until',''))<day: issues.append('Expired offer')
        except (ValueError,TypeError): issues.append('Invalid validity date')
        try:
            unit=decimal_value(p.get('price'),'price')/decimal_value(p.get('price_basis_quantity'),'basis')
            if decimal_value(p.get('moq'),'MOQ')>qty: issues.append('Below supplier MOQ')
            decimal_value(p.get('lead_time_days'),'lead time',allow_zero=True)
        except ValueError as exc: issues.append(str(exc))
        rows.append({**offer,'issues':issues,'comparable':not issues,'unit_price':str(unit) if unit is not None else None})
    # Never rank USD and INR together, or unlike Incoterms, by raw unit price.
    groups={}
    for row in rows:
        if row['comparable']:
            p=row['payload'];groups.setdefault((p['currency'],p['incoterm']),[]).append(row)
    for key,group in groups.items():
        group.sort(key=lambda r:D(r['unit_price']))
        for rank,row in enumerate(group,1): row['price_rank_within_terms']=rank
    return {'as_of':as_of,'quantity':str(qty),'uom':uom,'offers':rows,
            'note':'Price rank is within the same currency and Incoterm only. Freight, stock, delivery and supplier approval still need review.'}
