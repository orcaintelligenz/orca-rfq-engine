"""Deterministic pilot validation. No AI inference or external actions."""
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

CATEGORIES = ('nuts', 'bolts_screws', 'thread_forming', 'inserts', 'rivets', 'rivet_nuts',
              'self_clinching', 'self_piercing', 'cage_nuts', 'washers', 'weld_nuts',
              'weld_studs', 'sealing_plugs', 'wire_inserts', 'engineering_review')
EDITABLE = {'product_group','material','finish','immediate_quantity','annual_quantity',
            'uom','standard','drawing_revision','thread_specification','dimensions',
            'grip_range','drawing_reviewed'}
EDITABLE.update({'category_details','monthly_quantity','drawing_available','model_3d_available','crm_attached','internal_remark','product_subgroup','product_subcategory','target_price'})
EDITABLE.update({'requested_part_number','description','drawing_number','head_type','drive_type','target_currency'})

def reviewer_issues(fields):
    review=fields.get('operator_review') or {}
    if review.get('reviewed') is not True or not review.get('reviewer_name') or not review.get('reviewed_by'):
        return [{'code':'operator_review_required','field':'reviewer_name',
                 'message':'Enter the reviewer name and mark this line Reviewed before preparing a supplier enquiry.'}]
    return []

def decimal_value(value, name, allow_zero=False):
    try:
        number=Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError(f'{name} must be numeric')
    if not number.is_finite() or (number<0 if allow_zero else number<=0):
        raise ValueError(f'{name} must be finite and {"non-negative" if allow_zero else "positive"}')
    if abs(number)>Decimal('1e15') or number.as_tuple().exponent < -12:
        raise ValueError(f'{name} exceeds the supported amount or precision')
    return number

def classification_issue(category, description):
    """Only flag clear conflicts. Compound assemblies need human review."""
    if category not in ('nuts','cage_nuts','rivet_nuts','weld_nuts'):
        return ''
    text=str(description or '').casefold().replace('_',' ')
    if re.search(r'\b(?:nuts?|assembly|kit|sets?)\b',text):
        return ''
    if re.search(r'\b(?:screws?|bolts?)\b',text):
        return 'The description says screw or bolt but the selected group is for nuts. Check the drawing and choose Bolts screws if correct, or correct the description.'
    return ''

def category_candidate(description):
    """A hint only. Never assign a group or clear an approval from free text."""
    text=re.sub(r'[_/-]+',' ',str(description or '').lower())
    if re.search(r'\b(?:assembl(?:y|ies)|kits?|sets?|with|and|or|without)\b|[+&]',text):
        return None
    matches=set()
    for phrase,key in [('rivet nuts?','rivet_nuts'),('cage nuts?','cage_nuts'),
                       ('weld nuts?','weld_nuts'),('weld studs?','weld_studs'),
                       ('wire inserts?','wire_inserts'),('thread forming screws?','thread_forming'),
                       ('sealing plugs?','sealing_plugs'),('nuts?','nuts'),('inserts?','inserts'),
                       ('screws?|bolts?','bolts_screws'),('rivets?','rivets'),('washers?','washers')]:
        text,count=re.subn(r'\b(?:'+phrase+r')\b',' ',text)
        if count: matches.add(key)
    if re.search(r'\bscr\.',text): matches.add('bolts_screws')
    return next(iter(matches)) if len(matches)==1 else None

def fastener_hint(fields):
    """Propose draft corrections only for explicit, single flange fasteners."""
    if fields.get('document_only'):
        return {}
    desc=str(fields.get('description') or '').strip()
    match=re.fullmatch(r'(?:hex(?:agon(?:al)?)?[\s_-]+)?flang(?:e|ed)[\s_-]+(screw|bolt|nut)s?\b(.*)',desc,re.I)
    if not match or category_candidate(desc) not in ('nuts','bolts_screws'):
        return {}
    nut=match[1].lower()=='nut'
    group='nuts' if nut else 'bolts_screws'
    current=re.sub(r'[\s_]+',' ',str(fields.get('product_group') or '').lower()).strip()
    if current not in ('','general fasteners','general and standard fasteners','general & standard fasteners',group.replace('_',' ')):
        return {}
    # Do not treat an M8 x 20 length as a thread pitch.
    metric=re.fullmatch(r'\s*\(?\s*M(\d{1,3})\s*[x×]\s*(\d+(?:\.\d+)?)(?:\s*[x×]\s*(\d+(?:\.\d+)?))?(?:\s*[-,]\s*(?:PC[- ]?)?\d+(?:\.\d+)?g?)?\s*\)?',match[2],re.I)
    suffix=match[2].strip()
    if suffix.startswith('(')!=suffix.endswith(')') or (suffix and not metric):
        return {}
    changes={}
    if fields.get('product_group')!=group:
        changes['product_group']=group
    for key in ('product_subgroup','product_subcategory'):
        value=str(fields.get(key) or '').strip().lower()
        if value in ('','general fasteners','general fasterners','general and standard fasteners'):
            changes[key]=('Flange '+match[1].title()+'s' if key=='product_subgroup' else desc[:match.start(2)].replace('_',' ').title())
    if metric:
        diameter,pitch,length=metric.groups()
        if not fields.get('thread_specification') and (length or nut) and 0<float(pitch)<=6 and int(diameter)>float(pitch):
            changes['thread_specification']=f'M{diameter} x {pitch}'
        if length and not nut and not fields.get('dimensions') and changes.get('thread_specification') and float(length)>0:
            changes['dimensions']=f'M{diameter} x {pitch} x {length}'
    return changes

def grade_warning(fields):
    desc=str(fields.get('description') or '')
    grade=re.search(r'\bgrade\s*[:=-]?\s*(\d{1,2}\.\d)\b',str(fields.get('standard') or ''),re.I)
    stated=re.search(r'[-,](\d{1,2}\.\d)g?\s*\)?\s*$',desc,re.I)
    if grade and stated and re.search(r'\b(?:screw|bolt)s?\b',desc,re.I) and grade[1]!=stated[1]:
        return f'Description says {stated[1]} and specification says Grade {grade[1]}. Check the customer drawing and correct the conflicting value before review.'
    return ''

def validate_fields(fields, rules_confirmed=False, category_requirements=None):
    """Proposed rules deliberately stay a review hold until client confirmation."""
    issues=[]
    if fields.get('annual_formula') and not fields.get('annual_quantity'):
        suggestion=fields.get('annual_suggestion','unknown')
        issues.append({'code':'confirm_annual_basis','field':'annual_quantity',
            'message':f'Annual quantity formula suggests {suggestion}. Check whether demand is monthly and enter the confirmed annual quantity.'})
    if warning:=grade_warning(fields):
        issues.append({'code':'grade_conflict','field':'standard','message':warning})
    part_din=re.search(r'DIN[ -]*(\d+)',str(fields.get('requested_part_number')),re.I)
    spec_din=re.search(r'DIN[ -]*(\d+)',str(fields.get('standard')),re.I)
    if part_din and spec_din and part_din[1]!=spec_din[1]:
        issues.append({'code':'standard_conflict','field':'standard',
            'message':f'Part number contains DIN {part_din[1]} but standard says DIN {spec_din[1]}. Verify with engineering before correcting the part or standard.'})
    for field in ('requested_part_number','description','product_group','material','finish','immediate_quantity','uom'):
        if fields.get(field) in (None,''):
            issues.append({'code':'missing_field','field':field,'message':f'Missing {field.replace("_"," ")}.'})
    category=fields.get('product_group')
    conflict=classification_issue(category,fields.get('description'))
    if conflict:
        issues.append({'code':'classification_mismatch','field':'product_group','message':conflict})
    if category and category in (*CATEGORIES, *(category_requirements or {}).get('__custom_groups',[])) and '__approved_scope' in (category_requirements or {}) and category not in category_requirements['__approved_scope']:
        issues.append({'code':'category_policy_not_approved','field':'product_group','message':f'Category approval required for {str(category).replace("_"," ")}. A manager must approve the required fields in Business rules.'})
    for field in (category_requirements or {}).get(category,[]):
        value=(fields.get('category_details') or {}).get(field.split('.',1)[1]) if field.startswith('category_details.') else fields.get(field)
        if value in (None,''):
            issues.append({'code':'category_required_field','field':field,'message':f'Category policy requires {field.replace("_"," ")}.'})
    if category and category not in CATEGORIES and not (category in (category_requirements or {}).get('__custom_groups',[]) and '__approved_scope' in (category_requirements or {})):
        issues.append({'code':'invalid_category','field':'product_group','message':'Check this group in Configuration. Select the correct active category and verify its rules before continuing.'})
    for field in ('immediate_quantity','annual_quantity','monthly_quantity','target_price'):
        if fields.get(field) not in (None,''):
            try: decimal_value(fields[field],field,allow_zero=field=='annual_quantity')
            except ValueError as exc: issues.append({'code':'invalid_quantity','field':field,'message':str(exc)})
    if not fields.get('standard') and not (fields.get('drawing_reviewed') is True and fields.get('drawing_revision')):
        issues.append({'code':'technical_basis_unverified','field':'drawing_revision','message':'Confirm a standard or a reviewed drawing/revision; a candidate PDF match is not technical approval.'})
    if category in ('nuts','bolts_screws','thread_forming') and not fields.get('thread_specification'):
        issues.append({'code':'missing_thread','field':'thread_specification','message':'Thread specification needs review.'})
    if category in ('rivets','rivet_nuts') and not fields.get('grip_range'):
        issues.append({'code':'missing_grip','field':'grip_range','message':'Grip range needs review.'})
    if fields.get('document_only'):
        issues.append({'code':'document_requires_mapping','field':'source','message':'Document evidence is retained; item extraction/mapping and technical review are still required.'})
    if category=='engineering_review':
        issues.append({'code':'engineering_review','field':'product_group','message':'Non-standard/tooling item needs engineering review.'})
    if not rules_confirmed:
        issues.append({'code':'rules_not_confirmed','field':'policy','message':'Product rules are awaiting approval. Open Business rules and ask a manager to approve the required fields before sending.'})
    return issues

def route_line(fields, eligible_suppliers, rules_confirmed=False, category_requirements=None):
    if validate_fields(fields,rules_confirmed,category_requirements): return 'REVIEW_HOLD'
    # Capability evidence is exact pilot scope, not inferred from a category name.
    qualified=[s for s in eligible_suppliers if s.get('eligibility')=='approved'
               and fields.get('requested_part_number') in s.get('approved_part_numbers',[])]
    return 'PURCHASE' if qualified else 'SOURCING'

def selling_price(cost, percent, basis):
    cost=decimal_value(cost,'cost');percent=decimal_value(percent,'percent',allow_zero=True)
    if basis=='margin':
        if percent>=100: raise ValueError('Margin must be less than 100 percent')
        result=cost/(1-percent/100)
    elif basis=='markup': result=cost*(1+percent/100)
    else: raise ValueError('Basis must be margin or markup')
    return result.quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
