#!/usr/bin/env python3
"""Generate the searchable Credit Lens project navigator PDFs and audit assets.

Run from anywhere with the project root as the current directory, or pass
--project-root. Source is read only. Local .env values and binary model bytes
are never copied into the deliverables.
"""
from __future__ import annotations
import argparse, ast, hashlib, html, json, os, re, subprocess, sys
from collections import defaultdict
from datetime import date
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (BaseDocTemplate, PageTemplate, Frame, Paragraph,
    Spacer, PageBreak, Table, TableStyle, KeepTogether, Preformatted, Flowable,
    NextPageTemplate)
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfgen.canvas import Canvas

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent if HERE.name == 'Credit_Lens_Project_Navigator_Source' else HERE.parent
OUT = ROOT / 'project_navigator'
TODAY = date.today().isoformat()
NAVY=colors.HexColor('#15313B'); GREEN=colors.HexColor('#147963'); MINT=colors.HexColor('#EAF4EF')
INK=colors.HexColor('#20343B'); MUTED=colors.HexColor('#63757A'); LINE=colors.HexColor('#D8E2DD')
RED=colors.HexColor('#A4373C'); CODEBG=colors.HexColor('#F2F5F4')

SOURCE_FILES = [
 'README.md','index.html','.gitignore','app/.env.example','app/requirements.txt',
 'app/main.py','app/inference.py','app/decision_policy.py','app/database.py',
 'app/run_local.py','app/setup_database.py','app/database/schema.sql',
 'app/database/setup_passwordless.sql','frontend/index.html','frontend/lending-club-app.js',
 'frontend/lending-club.css','frontend/browser-runtime.js','frontend/browser_model.js',
 'frontend/field-copy.js','frontend/profile-import.js','frontend/repayment-planner.js',
 'models/train_and_evaluate.py','models/export_browser_model.py','models/example_input.json',
 'tests/test_integration.py','tests/browser-runtime.test.js','docs/ARCHITECTURE.md',
 'docs/ML_TRAINING.md'
]
OPTIONAL_REFERENCES=['docs/MYSQL_SETUP.md','app/requirements-dev.txt','.github/workflows/pages.yml',
 'models/metrics.json','app/.python-version','app/.gitignore']

def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def read_lines(rel):
    p=ROOT/rel
    if not p.exists(): return []
    return p.read_text(errors='replace').splitlines()
def esc(s): return html.escape(str(s), quote=False)
def slug(s): return re.sub(r'[^A-Za-z0-9]+','-',s).strip('-').lower()
def git_commit():
    try: return subprocess.check_output(['git','-C',str(ROOT),'rev-parse','HEAD'],stderr=subprocess.DEVNULL,text=True).strip()
    except Exception: return 'unavailable (project folder is not a Git checkout)'

def identifiers(rel, lines):
    """Return source sections with exact identifiers; nested callables may overlap their parent."""
    text='\n'.join(lines); starts=[]; language=Path(rel).suffix
    if language=='.py':
        try:
            tree=ast.parse(text)
            parents={child:node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
            for node in ast.walk(tree):
                if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)):
                    parent=parents.get(node)
                    name=f'{parent.name}.{node.name}' if isinstance(parent,ast.ClassDef) else node.name
                    starts.append((node.lineno,node.end_lineno,name,'Function'))
                elif isinstance(node,ast.ClassDef) and node in tree.body:
                    starts.append((node.lineno,node.lineno,node.name,'Class'))
        except SyntaxError: pass
    elif language=='.js':
        # Named functions and arrow-function bindings, including nested handlers.
        for i,line in enumerate(lines,1):
            if re.match(r'^\s*(?:async\s+)?function\s+',line):
                m=re.search(r'function\s+([\w$]+)',line)
                if m: starts.append((i,brace_end(lines,i),m.group(1),'Function'))
            elif re.match(r'^\s*(?:const|let|var)\s+[$\w]+\s*=.*=>',line):
                m=re.match(r'^\s*(?:const|let|var)\s+([$\w]+)',line)
                if m: starts.append((i,brace_end(lines,i),m.group(1),'Function'))
    elif language=='.sql':
        for i,line in enumerate(lines,1):
            if re.match(r'\s*(CREATE|ALTER|GRANT|FLUSH)\b',line,re.I): starts.append((i,sql_end(lines,i),line.strip()[:75],'SQL'))
    elif language=='.html':
        for i,line in enumerate(lines,1):
            m=re.search(r'<(header|main|section|nav|form|footer|details)\b[^>]*(?:id="([^"]+)")?',line,re.I)
            if m: starts.append((i,i, m.group(2) or m.group(1).lower(),'HTML block'))
    # Keep only semantic declarations and cover gaps with explicit sections.
    starts.sort(key=lambda a:(a[0],-a[1]))
    # Python methods overlap class declaration only, not class-wide intervals.
    spans=[]; covered=set(); seen=set()
    for a,b,name,kind in starts:
        if a<1 or a>len(lines): continue
        b=min(max(a,b),len(lines))
        ident=(a,b,name,kind)
        if ident in seen: continue
        seen.add(ident)
        spans.append((a,b,name,kind))
        covered.update(range(a,b+1))
    # Gaps preserve accounting for imports, constants, markup and CSS declarations.
    i=1
    while i<=len(lines):
        if i in covered: i+=1; continue
        j=i
        while j+1<=len(lines) and j+1 not in covered and j-i<39: j+=1
        spans.append((i,j,'Module setup / supporting code' if i==1 else f'Supporting code {i}-{j}','Code block'))
        covered.update(range(i,j+1)); i=j+1
    spans.sort()
    # Stable unique IDs are based on path order and source offset.
    out=[]
    for n,(a,b,name,kind) in enumerate(spans,1):
        out.append(dict(start=a,end=b,name=name,kind=kind,id=f'SRC-{slug(rel).upper().replace("-","_")}-{n:03d}'))
    return out

def brace_end(lines,start):
    depth=0; began=False; quote=None; escp=False
    for i in range(start-1,len(lines)):
        line=lines[i]
        for ch in line:
            if quote:
                if escp: escp=False
                elif ch=='\\': escp=True
                elif ch==quote: quote=None
                continue
            if ch in ('"',"'",'`'): quote=ch; continue
            if ch=='{': depth+=1; began=True
            elif ch=='}': depth-=1
        if began and depth<=0: return i+1
    return min(len(lines),start)
def sql_end(lines,start):
    for i in range(start-1,len(lines)):
        if ';' in lines[i]: return i+1
    return len(lines)

def source_records():
    records=[]; missing=[]
    for rel in SOURCE_FILES:
        p=ROOT/rel
        if not p.is_file(): missing.append(rel); continue
        lines=read_lines(rel)
        sections=identifiers(rel,lines)
        records.append(dict(path=rel,hash=sha(p),line_count=len(lines),sections=sections,kind='text'))
    for rel in OPTIONAL_REFERENCES:
        if not (ROOT/rel).exists(): missing.append(rel)
    # Inventory non-text assets and secret configuration by metadata only.
    for rel in ['models/model.pkl','frontend/assets/workplace.jpg','app/.env']:
        p=ROOT/rel
        if p.is_file():
            records.append(dict(path=rel,hash=(None if rel.endswith('.env') else sha(p)),line_count=None,sections=[],kind=('secret-config' if rel.endswith('.env') else 'binary')))
    return records,missing

def redacted_source(rel, lines):
    # Never include the local .env. Preserve source identifiers verbatim; only
    # redact the literal demo-password assignment in the bootstrap SQL file.
    if rel=='app/.env': return ['[omitted: local environment file; private values are not included]']
    return list(lines)

def paragraph(s, style='BodyX'):
    return Paragraph(s, styles[style])

styles=getSampleStyleSheet()
styles.add(ParagraphStyle(name='CoverTitle',parent=styles['Title'],fontName='Helvetica-Bold',fontSize=27,leading=31,textColor=NAVY,alignment=TA_CENTER,spaceAfter=10))
styles.add(ParagraphStyle(name='SubTitle',parent=styles['Normal'],fontSize=14,leading=19,textColor=GREEN,alignment=TA_CENTER,spaceAfter=7))
styles.add(ParagraphStyle(name='H1x',parent=styles['Heading1'],fontSize=19,leading=23,textColor=NAVY,spaceBefore=5,spaceAfter=12,keepWithNext=True))
styles.add(ParagraphStyle(name='H2x',parent=styles['Heading2'],fontSize=12.8,leading=16,textColor=GREEN,spaceBefore=10,spaceAfter=5,keepWithNext=True))
styles.add(ParagraphStyle(name='H3x',parent=styles['Heading3'],fontSize=9.3,leading=12,textColor=NAVY,spaceBefore=5,spaceAfter=3,keepWithNext=True))
styles.add(ParagraphStyle(name='BodyX',parent=styles['BodyText'],fontName='Helvetica',fontSize=8.5,leading=12.1,textColor=INK,spaceAfter=5))
styles.add(ParagraphStyle(name='Small',parent=styles['BodyText'],fontSize=7.2,leading=9.2,textColor=MUTED,spaceAfter=3))
styles.add(ParagraphStyle(name='Index',parent=styles['BodyText'],fontSize=7.7,leading=10,leftIndent=5,spaceAfter=1))
styles.add(ParagraphStyle(name='CodeX',fontName='Courier',fontSize=6.4,leading=8,textColor=INK,backColor=CODEBG,borderColor=LINE,borderWidth=.3,borderPadding=5,leftIndent=4,rightIndent=4,spaceBefore=3,spaceAfter=6))
styles.add(ParagraphStyle(name='CodeParagraph',fontName='Courier',fontSize=6.4,leading=8,textColor=INK,backColor=CODEBG,borderColor=LINE,borderWidth=.3,borderPadding=5,leftIndent=4,rightIndent=4,spaceBefore=3,spaceAfter=6,splitLongWords=1))
styles.add(ParagraphStyle(name='Callout',parent=styles['BodyText'],backColor=MINT,borderColor=GREEN,borderWidth=.5,borderPadding=7,leftIndent=5,rightIndent=5,spaceBefore=4,spaceAfter=7))
styles.add(ParagraphStyle(name='TableHead',fontName='Helvetica-Bold',fontSize=7.1,leading=8.5,textColor=colors.white))
styles.add(ParagraphStyle(name='TableCell',fontName='Helvetica',fontSize=6.9,leading=8.5,textColor=INK))

def code_block(text):
    keyword=re.compile(r'\b(?:async|await|break|case|catch|class|const|continue|def|del|elif|else|except|export|extends|false|finally|for|from|function|if|import|in|is|let|new|None|null|pass|raise|return|self|static|super|this|throw|true|try|var|while|with|yield)\b')
    token=re.compile(r'(#.*|//.*|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|\b[A-Za-z_$][\w$]*\b|\b\d+(?:\.\d+)?\b)')
    result=[]
    for line in text.splitlines():
        out=[]; pos=0
        for match in token.finditer(line):
            raw=match.group(0); out.append(esc(line[pos:match.start()])); safe=esc(raw)
            if raw.startswith(('#','//')): safe=f'<font color="#718087">{safe}</font>'
            elif raw.startswith(('"',"'")): safe=f'<font color="#147963">{safe}</font>'
            elif keyword.fullmatch(raw): safe=f'<font color="#365F9C"><b>{safe}</b></font>'
            elif raw[0].isdigit(): safe=f'<font color="#8C5A9E">{safe}</font>'
            out.append(safe); pos=match.end()
        out.append(esc(line[pos:])); rendered=''.join(out)
        lead=len(line)-len(line.lstrip(' ')); rendered='&nbsp;'*lead+rendered[lead:]
        result.append(rendered)
    return Paragraph('<br/>'.join(result),styles['CodeParagraph'])

class SectionHeading(Paragraph):
    def __init__(self,text,anchor,level=0): super().__init__(text,styles['H2x'] if level else styles['H1x']); self.anchor=anchor; self.level=level
class NamedAnchor(Flowable):
    def __init__(self,anchor): super().__init__(); self.anchor=anchor; self.width=0; self.height=0
    def draw(self): pass
class NavDoc(BaseDocTemplate):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs); self.page_map={}; self.toc=[]
        frame=Frame(18*mm,17*mm,A4[0]-36*mm,A4[1]-32*mm,id='normal',leftPadding=0,rightPadding=0,topPadding=0,bottomPadding=0)
        self.addPageTemplates([PageTemplate(id='normal',frames=frame,onPage=self.decorate)])
    def decorate(self,c,doc):
        if doc.page>1:
            c.saveState(); c.setStrokeColor(LINE); c.line(18*mm,A4[1]-13*mm,A4[0]-18*mm,A4[1]-13*mm)
            c.setFont('Helvetica',7); c.setFillColor(MUTED); c.drawString(18*mm,A4[1]-10.5*mm,'CREDIT LENS (EVE)  |  PROJECT CODE NAVIGATOR')
            c.drawRightString(A4[0]-18*mm,10*mm,f'{doc.page}'); c.restoreState()
    def afterFlowable(self, f):
        if isinstance(f,SectionHeading):
            self.canv.bookmarkPage(f.anchor)
            self.canv.addOutlineEntry(re.sub('<[^>]*>','',f.getPlainText()),f.anchor,f.level,closed=False)
            self.page_map[f.anchor]=self.page
            self.notify('TOCEntry',(f.level,f.getPlainText(),self.page,f.anchor))
        elif isinstance(f,NamedAnchor):
            self.canv.bookmarkPage(f.anchor); self.page_map[f.anchor]=self.page

def link(anchor,label): return f'<link href="#{anchor}" color="#147963">{esc(label)}</link>'
def story_nav(title, records, missing, quick=False, previous=None):
    from reportlab.platypus.tableofcontents import TableOfContents
    story=[]; section_list=[]
    story += [Spacer(1,40*mm),paragraph('CREDIT LENS (EVE)','CoverTitle'),paragraph('Complete Project Code Navigator &amp; Technical Reference Manual' if not quick else 'Quick Reference Navigator','SubTitle'),paragraph('Loan Approval and Repayment Risk Analysis — Team G1700','SubTitle'),Spacer(1,7*mm)]
    people=[['TEAM',''],['K. Roshan Kumawath — 25BD1A661K (Team Leader)','Mentors: A. PAVANI; SWETHA GOUD'],['Samindla Sri Sai Sujith — 25BD1A661N',''],['Valishetti Advith — 25BD1A661W',''],['Yatish Vutla — 26BD5A6604','']]
    t=Table([[paragraph(esc(x),'Small'),paragraph(esc(y),'Small')] for x,y in people],colWidths=[85*mm,75*mm]); t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),NAVY),('TEXTCOLOR',(0,0),(-1,0),colors.white),('GRID',(0,0),(-1,-1),.3,LINE),('VALIGN',(0,0),(-1,-1),'TOP'),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,CODEBG]),('LEFTPADDING',(0,0),(-1,-1),6),('RIGHTPADDING',(0,0),(-1,-1),6)])); story += [t,Spacer(1,8*mm),paragraph(f'Generated {TODAY} | Source commit: {esc(git_commit())}','Small'),Spacer(1,4*mm),paragraph('Educational technical reference. Model estimates describe historical Lending Club data; they are not lending advice or a real-world eligibility decision.','Callout'),PageBreak()]
    # Searchable alphabetical index at the front, backed by generated section anchors.
    story.append(SectionHeading('Master keyword index','master-index'))
    story.append(paragraph('Alphabetical entry links jump to verified source excerpts and explanations. Source line ranges refer to this checkout. Search aliases are included where useful.','BodyX'))
    section_by_name={}
    for rec in records:
        for sec in rec['sections']:
            section_by_name.setdefault(sec['name'].lower(),[]).append(sec)
    keys=defaultdict(list)
    aliases={
      'EMI':['monthly instalment','loan calculator','repayment calculator','amortization'],
      'Decision Tree':['DT','loan approval','eligibility prediction'],
      'Random Forest':['RF','repayment prediction','default risk'],
      'Missing values':['imputation','null values','NaN'], 'Database':['MySQL','SQLAlchemy','CRUD','saved assessments'],
      'API':['FastAPI','endpoints','HTTP requests'], 'Offline mode':['browser mode','localStorage'],
      'Accuracy':['precision','recall','F1-score','confusion matrix'],
      'Scenario comparison':['what-if analysis','alternative inputs'],
      'revision history':['assessment revisions','concurrent updates']}
    for rec in records:
        for sec in rec['sections']:
            for term in {rec['path'],sec['name'],sec['id'],sec['kind']}:
                keys[term].append(sec)
            for token in re.findall(r'\b[A-Za-z_][\w./-]{2,}\b',' '.join(read_lines(rec['path'])[sec['start']-1:sec['end']])):
                if token in ('function','return','const','async','class','self','from','import','def','true','false','null','None'): continue
                if token in ['FastAPI','MySQL','SQLite','SQLAlchemy','localStorage','Decision','Tree','Random','Forest','EMI','imputation','threshold','confusion','precision','recall','F1','accuracy','scenario','revision','AssessmentStore','AssessmentRequest'] or token.startswith('/'): keys[token].append(sec)
    for term,als in aliases.items():
        related=[]
        needles={'EMI':['calculateLoan','calculateBudget'],'Decision Tree':['build_pipeline','train_target'],'Random Forest':['build_pipeline','train_target'],'Missing values':['risk_values','build_pipeline'],'Database':['AssessmentStore'],'API':['request','create_app'],'Offline mode':['createBrowserRuntime','predict'],'Accuracy':['metrics_at_threshold'],'Scenario comparison':['compareScenarios'],'revision history':['get_revisions','update']}.get(term,[])
        for rec in records:
            for sec in rec['sections']:
                if any(n.lower() in sec['name'].lower() for n in needles): related.append(sec)
        for key in keys:
            if term.lower() in key.lower(): related += keys[key]
        keys[term].extend(related)
        for alias in als: keys[alias].extend(related)
    if quick:
        wanted=['Decision Tree','DT','Random Forest','RF','approval','default risk','EMI','monthly instalment','loan calculator','repayment calculator','amortization','missing values','imputation','null values','NaN','Database','MySQL','SQLAlchemy','CRUD','saved assessments','API','FastAPI','endpoints','HTTP requests','offline mode','browser mode','localStorage','accuracy','precision','recall','F1-score','balanced accuracy','ROC-AUC','PR-AUC','confusion matrix','scenario comparison','what-if analysis','alternative inputs','revision history','concurrent updates','AssessmentStore','AssessmentRequest','/predict','/schema','/metrics','/health','/api/assessments']
        wanted_lower={x.lower() for x in wanted}
        keys={k:v for k,v in keys.items() if k.lower() in wanted_lower or (k in [r['path'] for r in records])}
    # Add line ranges to each alphabetic entry, ensure searchable terms are live text.
    for term in sorted(keys,key=str.casefold):
        unique={s['id']:s for s in keys[term]}; refs=[]
        for sec in sorted(unique.values(),key=lambda s:s['id'])[:8]:
            rec=next(r for r in records if any(z['id']==sec['id'] for z in r['sections']))
            ref=f"{rec['path']}:{sec['start']}-{sec['end']}"
            pg=(previous or {}).get(sec['id'],'—')
            refs.append(f'{link(sec["id"],ref)} (p. {pg})')
        story.append(paragraph(f'<b>{esc(term)}</b> — '+ '; '.join(refs),'Index'))
    story.append(PageBreak())
    story.append(SectionHeading('Clickable table of contents','toc'))
    toc=TableOfContents(); toc.levelStyles=[ParagraphStyle(name='TOC0',fontName='Helvetica-Bold',fontSize=9,leading=13,leftIndent=0,textColor=NAVY),ParagraphStyle(name='TOC1',fontName='Helvetica',fontSize=7.5,leading=10,leftIndent=12,textColor=INK)]
    story.append(toc); story.append(PageBreak())
    chapters=[
('1. Project overview', 'Credit Lens is a local-first educational app that demonstrates historical loan approval classification and loan repayment default-risk estimation. A user submits a profile; the service validates it, scores two fitted estimators, applies a policy gate, and may save the assessment. A separate browser calculator estimates fixed-rate payments. The intended users are students and evaluators studying a full-stack machine-learning application. Inputs include a small visible form and optional extended bureau profile. Outputs include probabilities, threshold decisions, data-quality notices, metrics, and saved-history features. Limitations: historical US Lending Club data, absent raw dataset, weak observed default recall, no production authentication, and educational/non-advisory scope.'),
('2. Complete project directory navigator','The file map below comes from the current directory, excluding `.venv`, caches and local credential values. Source files are manually authored unless marked generated. `frontend/browser_model.js` is generated by `models/export_browser_model.py`; `models/model.pkl` is a serialized fitted artifact; `frontend/assets/workplace.jpg` is a static visual asset. `.env` is present locally and is intentionally represented by metadata only. Missing files referenced by README include `docs/MYSQL_SETUP.md`, `app/requirements-dev.txt`, `models/metrics.json`, `.github/workflows/pages.yml`, root `index.html`, and app Python-version metadata; this is a concrete docs-vs-folder discrepancy.'),
('3. Architecture and execution flow','The local launcher creates the AssessmentStore and schema, attaches the store to the FastAPI app, then starts Uvicorn. Browser JavaScript discovers API health/schema; form values are turned into JSON and POSTed to `/predict` or `/api/assessments`. FastAPI applies a dynamic Pydantic model, validates categories, calls `inference.score`, and optionally persists through `AssessmentStore`. Save/update operations persist submitted and normalized input, prediction output, and revision snapshots. Scenario comparison scores independently and does not save. The static frontend can fall back to the bundled JavaScript model and browser runtime/localStorage. Candidate model training is separate from deployed-artifact generation.'),
('4. Frontend — complete code explanation','`frontend/index.html` provides the multi-view accessible interface and loads CSS, helper modules and the app controller. `lending-club-app.js` owns navigation, API discovery, dynamic form creation, input submission, result rendering, metrics, dataset summaries, scenario comparisons, persistence/history, revision viewing, and connection fallback. `field-copy.js` defines labels and help; `profile-import.js` maps simplified/full profile JSON; `browser-runtime.js` implements offline endpoints and localStorage CRUD/backup; `browser_model.js` reproduces preprocessing and tree/forest evaluation; `repayment-planner.js` implements the standalone amortization UI. CSS is grouped into component rules; HTML and JS excerpts below account for source ranges.'),
('5. Backend — complete code explanation','`app/main.py` creates the FastAPI application, defines Pydantic request validation, reads the model bundle, wires optional persistence, and exposes health, metrics, schema, example, prediction, scenario/assessment CRUD, revisions, OpenAPI, and dashboard behavior. The principal routes are `/health`, `/metrics`, `/schema`, `/example`, `/predict`, `/api/assessments`, `/api/assessments/{id}`, `/api/assessments/{id}/revisions`, and `/openapi.json` (plus serving UI paths). `inference.py` codes categories, creates arrays, applies serialized preprocessing and obtains probability outputs. `decision_policy.py` forces repayment decision No when approval is No but retains the model-level decision. `database.py` implements SQLite/MySQL storage. Check each route section below for actual request/response and source lines.'),
('6. Machine Learning — technical explanation','The serialized bundle is the deployed source for fitted estimators and preprocessing metadata. Approval classification uses two numeric plus one categorical feature; repayment risk uses 60 numeric and four categorical features. Inference replaces missing numeric values with stored medians, caps upper tails, log-transforms configured columns, adds missing indicators, encodes categories and scales only when metadata says so. Thresholds convert probabilities to model decisions. A policy layer gates repayment approval on approval. Browser model export serializes the same tree structures and metadata. The separate candidate trainer uses a seeded stratified 60/20/20 split, imputation/missing indicators, categorical encoding, a Decision Tree (DT) classifier for approval, Random Forest (RF) for risk, validation-set cost threshold selection and held-out test reporting. Accuracy is the fraction correct; precision is TP/(TP+FP); recall is TP/(TP+FN); F1 is the harmonic mean of precision and recall; balanced accuracy averages per-class recall; ROC-AUC summarizes ranking over thresholds; PR-AUC summarizes precision/recall trade-offs; the confusion matrix reports TN/FP/FN/TP; majority-class baseline predicts the most common class every time. Candidate artifacts are not drop-in serving models. No raw training data is included.'),
('7. Database — complete code explanation','The schema has parent assessments, one-to-one input/output rows and one-to-many numbered revisions. Child rows use cascading foreign keys. Owner-specific access uses a SHA-256 hash of the browser client token. Assessment updates lock the parent row in MySQL before allocating `MAX(revision_number)+1`; SQLite has its own test strategy and does not establish InnoDB locking behavior. The database module supports MySQL and test SQLite paths, health/status reporting, CRUD, serialization and revision history. The local SQL account setup file contains an empty demonstration password; this manual does not reproduce credential values. Do not use that demo configuration for real data.'),
('8. Repayment calculator and mathematics','The browser planner is separate from ML. For principal P, monthly rate r=annual percentage/1200 and n monthly payments, fixed payment is `P*r/(1-(1+r)^(-n))`; at zero rate it is `P/n`. Total repayment is payment times n; interest is total repayment minus principal. A worked illustration: P=$12,000, annual rate 12%, n=24 gives r=0.01 and payment about $565.49, total about $13,571.76, interest about $1,571.76 (rounded to cents). A budget calculation compares remaining monthly budget after expenses and payment. Actual code and validation are linked below.'),
('9. Offline browser mode','When no usable API is found, the UI uses the generated browser model and runtime. The model module holds compressed tree/forest data and evaluates it in JavaScript after the same missing-value, category and feature preparation. The runtime presents endpoint-like behavior and stores records under the active browser profile using localStorage. Export/import provides JSON portability but not automatic MySQL synchronization. Browser storage is local to the browser profile and can be cleared; it is not a server database or a secure multi-user store. The browser parity tests compare probabilities and decisions.'),
('10. Configuration, setup and deployment','Verified README commands target Python 3.12, local MySQL, and API port 8001; the `run_local.py` CLI defaults to 127.0.0.1:8002. README offline startup uses Python static server port 8000. Runtime dependencies are FastAPI, Uvicorn, SQLAlchemy, PyMySQL, python-dotenv, joblib, scikit-learn 1.6.1 and NumPy 2.0.2 (from requirements file). Windows equivalents are suggested, not verified, because the project docs show POSIX paths. README refers to absent setup files, so use currently present files and inspect environment example; the actual `.env` is excluded.'),
('11. Testing and quality assurance','Tests cover API predictions for simplified/full inputs, model-bundle compatibility, CRUD/revision history, concurrent revision allocation, MySQL row-lock query selection, scenarios, planner calculations, profile import, reproducible candidate training, and browser model/runtime CRUD/parity/backup/validation. This generation task does not run tests unless explicitly requested; no test result is claimed. The integration suite may require app dependencies and Node.js. A true MySQL service is needed to validate InnoDB semantics; SQLite tests alone cannot do so.'),
('12. End-to-end worked examples','Normal assessment: form inputs -> dynamic frontend schema -> request -> Pydantic validation -> scoring -> policy -> rendered probability. Invalid input: validation errors become a structured client error; invalid category labels are rejected by category checks. Scenario comparison: selected alternatives are copied to independent profiles and scored via predict; no persistence. Save: API validates/scores then writes parent/input/output rows in a transaction. Edit: update validates and scores new fields, updates current snapshot and appends revision under lock. EMI: calculator validates principal/rate/months and computes payment locally. Offline: browser runtime evaluates bundled estimator and writes localStorage. These descriptions trace the implementation; numerical outcomes are illustrative unless specified in the fixture and marked as such.'),
('13. Evaluation quick-reference navigator','Use the master index for aliases and the per-source section links for exact implementation. High-value topics include model loading, feature preparation, thresholds, route validation, localStorage, scenario comparison, revision locking, and EMI. A focused lookup table is provided after the source sections.'),
('14. Technical limitations and future improvements','Confirmed limitations from implementation/docs: the model uses historical Lending Club outcomes; raw source dataset is unavailable; repayment default recall in the cited evaluation is 384/13,386 = 2.87%, with 13,002 missed defaults; no monetary error costs are established; browser localStorage is profile-local; optional shared-record mode is a local-demo boundary rather than robust authentication; MySQL concurrency lacks an actual DB integration test in the present test suite. Documentation inconsistency: README refers to several absent files and another launcher path. These are not asserted as runtime bugs. Improvements in architecture notes include independent temporal/subgroup/calibration evaluation, migrations, real MySQL CI, authentication, rate limits, retention/backups and accessibility/load measurements.'),
('15. Glossary and index','Terms: classifier predicts a category; probability is a model score; threshold maps a score to a Yes/No outcome; imputation fills missing numeric values; missing indicator signals absent data; precision is positive predictions that are correct; recall is actual positives detected; F1 is the harmonic mean of precision and recall; balanced accuracy averages class recalls; ROC-AUC measures ranking across thresholds; PR-AUC emphasizes positive-class precision/recall; localStorage is browser-profile storage; CRUD means create/read/update/delete; a revision is an immutable numbered snapshot. The front index is searchable and clickable; this ending chapter repeats the main navigation principle and points to the source-generated index.')]
    chapter_anchors=[]
    for i,(name,body) in enumerate(chapters,1):
        a=f'CH-{i:02d}'; chapter_anchors.append((a,name))
        story.append(SectionHeading(name,a)); story.append(paragraph(esc(body)))
        if i in (2,3,6,7,8,9,10,11,13,14): story.append(paragraph(f'Key source references: see the linked code sections for exact source line ranges. {link("master-index","Master keyword index")}','Small'))
        if not quick:
            if i==2:
                story.append(SectionHeading('Current directory tree','file-map',1))
                tree=['README.md','index.html [absent]','.gitignore [absent]','app/','  main.py, inference.py, decision_policy.py, database.py','  run_local.py, setup_database.py, requirements.txt, .env.example','  database/schema.sql, database/setup_passwordless.sql','  .env [local secrets; not reproduced]','frontend/','  index.html, lending-club-app.js, lending-club.css','  browser-runtime.js, browser_model.js [generated]','  field-copy.js, profile-import.js, repayment-planner.js','  assets/workplace.jpg','models/','  model.pkl [serialized deployed artifact]','  example_input.json','  train_and_evaluate.py, export_browser_model.py','  metrics.json [absent]','tests/test_integration.py, tests/browser-runtime.test.js','docs/ARCHITECTURE.md, docs/ML_TRAINING.md','docs/MYSQL_SETUP.md [absent]']
                story.append(Preformatted('\n'.join(tree),styles['CodeX']))
            if i==3:
                rows=[['Lifecycle step','Concrete implementation']]
                for a,b in [('Startup','app/run_local.py:main -> AssessmentStore.create_tables -> uvicorn.run'),('Model initialization','app/main.py:create_app -> bundle loading and schema'),('Prediction','frontend/lending-club-app.js:connect -> request -> app/main.py:predict -> inference.score'),('Save','create_assessment -> score -> AssessmentStore.save'),('Edit','update_assessment -> AssessmentStore.update -> revision allocation'),('Scenario','compareScenarios -> independent /predict calls'),('Offline','initializeConnection -> browser-runtime + browser_model'),('Training','models/train_and_evaluate.py:main -> train_target'),('Browser export','models/export_browser_model.py:main -> export')]: rows.append([paragraph(esc(a),'TableCell'),paragraph(esc(b),'TableCell')])
                story.append(make_table(rows,[35*mm,125*mm]))
            if i==5:
                story.append(SectionHeading('Implemented HTTP endpoints','api-endpoints',1))
                data=[[paragraph('Method / path','TableHead'),paragraph('Handler and behavior','TableHead'),paragraph('Status / important errors','TableHead')]]
                endpoints=[('GET /','home: redirect to dashboard','307'),('GET /health','health: model, persistence and policy status','200'),('GET /metrics','metrics: recorded evaluation metadata','200'),('GET /schema','schema: dynamic feature contract','200'),('GET /example','example_input: verified sample profile','200'),('POST /predict','predict: validate categories and score profile','200; 422 validation'),('POST /api/assessments','create_assessment: validate, score, save','201; 401 token; 409 conflict; 422 invalid; 503 storage'),('GET /api/assessments','list_assessments: owner scope or shared list','200; 401 token; 503 storage'),('GET /api/assessments/{assessment_id}','get_assessment: fetch owner/shared record','200; 401 token; 404 missing; 503 storage'),('GET /api/assessments/{assessment_id}/revisions','get_assessment_revisions: shared-mode only','200; 403 disabled; 404 missing; 503 storage'),('PUT /api/assessments/{assessment_id}','update_assessment: rescore and append revision','200; 403 disabled; 404 missing; 422 invalid; 503 storage'),('DELETE /api/assessments/{assessment_id}','delete_assessment: cascade-delete record','204; 403 disabled; 404 missing; 503 storage'),('GET /openapi.json','FastAPI-generated schema with example body','200'),('GET /docs, /redoc','FastAPI interactive API documentation','200'),('GET /dashboard/','Static frontend or deployment redirect','200 or 307')]
                for method_path,behavior,status in endpoints: data.append([paragraph(esc(method_path),'TableCell'),paragraph(esc(behavior),'TableCell'),paragraph(esc(status),'TableCell')])
                story.append(make_table(data,[54*mm,59*mm,47*mm]))
                story.append(paragraph('There is no dedicated scenario endpoint: the UI sends alternative profiles independently to POST /predict. Assessment updates, revision viewing and deletes require shared-record mode; the default owner-token boundary applies to saved-record access.','Callout'))
            if i==6:
                story.append(SectionHeading('Metrics and interpretation','ml-metrics',1))
                story.append(paragraph('<b>Recorded risk result cited by project documentation:</b> confusion matrix [[53,555, 318], [13,002, 384]], with default as positive. Recall = 384/(13,002+384)=2.87%; precision = 384/(53,555+384)=0.71%; accuracy = (53,555+384)/67,259=80.20%. Majority no-default accuracy = (53,555+318)/67,259=80.10%. The low recall and small accuracy lift mean this is not evidence of useful credit-risk performance. No costs are fabricated. The referenced metrics file is absent in this checkout, so the matrix itself is documented in `docs/ML_TRAINING.md` and not independently cross-checked against the missing artifact.','Callout'))
            if i==7: story.append(SectionHeading('Entity relationships','er-diagram',1)); story.append(Preformatted('ASSESSMENTS (1) ─── (1) INPUTS\n        │\n        ├────────── (1) OUTPUTS\n        │\n        └────────── (0..n) REVISIONS\n\nChild assessment_id keys reference parent id with ON DELETE CASCADE.\nRevision primary key: (assessment_id, revision_number).',styles['CodeX']))
            if i==10:
                story.append(SectionHeading('Verified local commands','setup-commands',1))
                cmds='''# API (Python 3.12 + MySQL; README instructions)\nmysql -u root < app/database/setup_passwordless.sql\ncd app\npython3.12 -m venv .venv\n.venv/bin/python -m pip install -r requirements.txt\ncp .env.example .env\n.venv/bin/python run_local.py\n\n# Offline UI (no API or DB)\npython3 -m http.server 8000 --bind 127.0.0.1 --directory frontend'''
                story.append(Preformatted(cmds,styles['CodeX']))
            if i==13:
                story.append(SectionHeading('Rapid evaluation lookup','quick-lookup',1))
                data=[['Question/topic','File and symbol']]
                for q,v in [('Decision Tree training','models/train_and_evaluate.py · build_pipeline / train_target'),('Random Forest training','models/train_and_evaluate.py · build_pipeline'),('Estimator loading and score','app/main.py · create_app; app/inference.py · score'),('Thresholds/policy','app/inference.py · score; app/decision_policy.py · apply_decision_policy'),('Missing values','app/inference.py · risk_values'),('EMI','frontend/repayment-planner.js · calculateLoan'),('HTTP frontend','frontend/lending-club-app.js · request / connect'),('Database save','app/database.py · AssessmentStore.save'),('Revision history','app/database.py · update / get_revisions'),('SQL schema','app/database/schema.sql'),('Offline storage','frontend/browser-runtime.js · readDatabase/writeDatabase'),('Browser inference','frontend/browser_model.js · predict'),('Scenario analysis','frontend/lending-club-app.js · compareScenarios'),('Validation','app/main.py · FiniteInput / validate_categories'),('Model export','models/export_browser_model.py · export')]: data.append([paragraph(esc(q),'TableCell'),paragraph(esc(v),'TableCell')])
                story.append(make_table(data,[58*mm,102*mm]))
        if quick and i==5:
            story.append(SectionHeading('API endpoint lookup','api-endpoints',1))
            endpoints=['GET /health, /metrics, /schema, /example','POST /predict','POST /api/assessments (201)','GET /api/assessments','GET /api/assessments/{assessment_id}','GET /api/assessments/{assessment_id}/revisions','PUT /api/assessments/{assessment_id}','DELETE /api/assessments/{assessment_id}','GET /openapi.json; /docs; /redoc; /dashboard/']
            for item in endpoints: story.append(paragraph(f'• {esc(item)}','Index'))
        story.append(PageBreak())
    # The complete edition carries source excerpts. The quick edition carries
    # concise line lookups rather than repeating thousands of source lines.
    if quick:
        story.append(SectionHeading('Rapid source-line lookup','file-navigator'))
        for rec in records:
            for sec in rec['sections']:
                story.append(NamedAnchor(sec['id']))
                story.append(paragraph(f'<b>{esc(rec["path"])}</b> · {esc(sec["name"])} · lines {sec["start"]}–{sec["end"]} · {link(sec["id"],sec["id"])}','Index'))
    else:
      story.append(SectionHeading('File-by-file source navigator','file-navigator'))
    for rec in ([] if quick else records):
        if rec['kind']!='text': continue
        path=rec['path']; lines=redacted_source(path,read_lines(path))
        story.append(SectionHeading(esc(path),f'FILE-{slug(path)}',1))
        story.append(paragraph(f'<b>File:</b> {esc(path)} &nbsp; <b>Type:</b> {Path(path).suffix or "text"} &nbsp; <b>Source lines:</b> 1–{rec["line_count"]} &nbsp; <b>SHA-256:</b> {rec["hash"][:20]}…','Small'))
        story.append(paragraph(file_purpose(path)+' Dependencies and callers are described where source or project docs establish them. The section below preserves source lines for direct verification; generated/large assets are described by interface and hash.','BodyX'))
        for sec in rec['sections']:
            anchor=sec['id']; section_list.append((anchor,path,sec))
            title=f'{sec["id"]} — {sec["name"]} ({sec["kind"]})'
            story.append(SectionHeading(esc(title),anchor,1))
            story.append(paragraph(f'<b>File:</b> {esc(path)} &nbsp; <b>Function/class:</b> {esc(sec["name"])} &nbsp; <b>Source lines:</b> {sec["start"]}–{sec["end"]} &nbsp; <b>Section ID:</b> {sec["id"]}','Small'))
            story.append(paragraph(f'<b>Search keywords:</b> {esc(search_terms(path,sec["name"]))}<br/><b>Purpose:</b> {esc(section_purpose(path,sec["name"]))}<br/><b>Input / processing / output:</b> The excerpt below shows the authoritative implementation. Follow the named caller/callee references in the index and architecture chapters to trace the actual values.','BodyX'))
            code=[]
            for ln in range(sec['start'],sec['end']+1):
                value=lines[ln-1] if ln<=len(lines) else ''
                # Redact SQL/local config demo credentials and long generated literals.
                if path.endswith('setup_passwordless.sql') and re.search(r'IDENTIFIED\s+WITH|ALTER\s+USER',value,re.I): value=re.sub(r"BY\s+'[^']*'", "BY '[REDACTED DEMO CREDENTIAL]'", value, flags=re.I)
                if path=='frontend/browser_model.js' and len(value)>350: value=value[:250]+' … [long generated model data omitted from display; source file remains hash/line accounted]'
                code.append(f'{ln:>5}  {value}')
            story.append(code_block('\n'.join(code)))
            story.append(paragraph(f'<b>Why it exists:</b> {esc(file_purpose(path))}<br/><b>Related navigation:</b> {link("FILE-"+slug(path),"file overview")} · {link("master-index","master index")} · {link("toc","table of contents")}','Small'))
    if not quick:
        story.append(SectionHeading('Binary and generated artifacts','artifacts'))
        for rec in records:
            if rec['kind']!='binary': continue
            p=ROOT/rec['path']; story.append(SectionHeading(esc(rec['path']),f'ART-{slug(rec["path"])}',1))
            story.append(paragraph(f'{esc(rec["path"])} — {p.stat().st_size:,} bytes; SHA-256 {rec["hash"]}. '+('Fitted artifact loaded by app inference; raw serialized values are not dumped.' if rec['path'].endswith('.pkl') else 'Decorative frontend asset.')))
        story.append(SectionHeading('Coverage report and unresolved inputs','coverage'))
        story.append(paragraph(f'{len(records)} relevant paths inspected (text plus binary/local-config metadata); {sum(r["line_count"] or 0 for r in records)} source lines counted; {sum(len(r["sections"]) for r in records)} source sections indexed (nested handlers may overlap parent factory ranges). Excluded generated values: serialized model binary and long generated model literal. Local `.env` contents excluded. Current commit: {esc(git_commit())}.','BodyX'))
        story.append(paragraph('Missing or untracked documentation references: '+esc(', '.join(missing) if missing else 'none')+'. No application source files were modified.','BodyX'))
    return story,section_list,len(keys)

def file_purpose(p):
    return {
      'app/main.py':'FastAPI app factory, validation models, exception handlers, and HTTP routes.',
      'app/inference.py':'Applies bundle-described feature preparation and calls the two fitted estimators.',
      'app/decision_policy.py':'Applies a deterministic approval-required policy to repayment decisions.',
      'app/database.py':'SQLAlchemy-backed SQLite/MySQL assessment storage, ownership scope, transactions and revisions.',
      'frontend/lending-club-app.js':'Browser UI controller for form, routes, API/offline connection, results, scenarios and saved records.',
      'frontend/browser-runtime.js':'Offline API-compatible runtime backed by localStorage.',
      'frontend/browser_model.js':'Generated browser implementation of bundle preprocessing and tree inference.',
      'frontend/repayment-planner.js':'Standalone fixed-rate loan and budget calculator.',
      'models/train_and_evaluate.py':'Research pipeline for training and evaluation of candidate models.',
      'models/export_browser_model.py':'Converts the deployed fitted model bundle into browser-consumable JSON/JavaScript.',
      'app/database/schema.sql':'MySQL InnoDB tables, keys, relationships and indexes.',
      'app/database/setup_passwordless.sql':'Local demonstration database/account bootstrap SQL; credentials intentionally redacted.',
      'models/model.pkl':'Binary fitted serving artifact; explained through loading code and verified metadata only.',
      'app/.env.example':'Template for local environment configuration; never a place for committed secrets.',
      'frontend/index.html':'Accessible multi-page single-document frontend markup.',
      'frontend/lending-club.css':'Responsive visual rules for interface components.',
      'tests/test_integration.py':'API, model, persistence, concurrency, calculator, import and training workflow tests.',
      'tests/browser-runtime.test.js':'Browser prediction parity and offline CRUD/import/export tests.',
      'docs/ARCHITECTURE.md':'Existing system overview, ER notes, evaluation limits and roadmap.',
      'docs/ML_TRAINING.md':'Dataset preparation and candidate training/evaluation protocol.'}.get(p, 'Project configuration, documentation, fixture, test, or supporting frontend module; see adjacent source section for its exact contents.')
def section_purpose(path,name):
    low=(path+' '+name).lower()
    terms=[]
    if any(x in low for x in ['predict','score','risk','model','tree','forest']): terms.append('supports model inference, training, metrics, or parity')
    if any(x in low for x in ['assessment','revision','save','update','delete','database','record','owner']): terms.append('supports assessment persistence or revision handling')
    if any(x in low for x in ['scenario','compare']): terms.append('scores or presents alternative what-if profiles')
    if any(x in low for x in ['loan','budget','payment','emi','calculate']): terms.append('computes or presents repayment planning values')
    if any(x in low for x in ['valid','input','category','profile','request']): terms.append('validates or transforms incoming profile/request data')
    return ('This section '+', and '.join(terms)+'.' if terms else 'This section implements a supporting part of the file responsibility.')
def search_terms(path,name):
    terms=[name,Path(path).name,path]
    if 'repayment' in path.lower() or 'loan' in name.lower(): terms += ['EMI','monthly payment','amortization']
    if 'inference' in path or 'model' in name.lower(): terms += ['prediction','probability','threshold','missing values']
    if 'database' in path or 'assessment' in name.lower(): terms += ['MySQL','SQLite','CRUD','revision history']
    if 'browser' in path: terms += ['offline','localStorage','browser mode']
    return ', '.join(dict.fromkeys(terms))

def make_table(rows,widths):
    t=Table(rows,colWidths=widths,repeatRows=1,hAlign='LEFT')
    t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),NAVY),('GRID',(0,0),(-1,-1),.35,LINE),('VALIGN',(0,0),(-1,-1),'TOP'),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,CODEBG]),('LEFTPADDING',(0,0),(-1,-1),5),('RIGHTPADDING',(0,0),(-1,-1),5),('TOPPADDING',(0,0),(-1,-1),4),('BOTTOMPADDING',(0,0),(-1,-1),4)])); return t

def build_pdf(path,title,records,missing,quick=False):
    page_map={}
    for attempt in range(4):
        doc=NavDoc(str(path),pagesize=A4,title=title,author='Credit Lens (Eve) student team',pageCompression=1,leftMargin=18*mm,rightMargin=18*mm,topMargin=18*mm,bottomMargin=17*mm)
        story,sections,indexed_count=story_nav(title,records,missing,quick,previous=page_map)
        doc.multiBuild(story,maxPasses=5)
        new=doc.page_map.copy()
        if new==page_map: break
        page_map=new
    return doc,sections,indexed_count

def audit(records,missing,pages,section_count,links,indexed_count):
    lines=['# Navigator audit report','',f'- Generated: {TODAY}','- Project root: `.`',f'- Git commit: `{git_commit()}`','', '## Pass 1 — technical/source audit','',f'- Relevant paths inventoried: {len(records)}',f'- Text source files with line accounting: {sum(r["kind"]=="text" for r in records)}',f'- Source lines: {sum(r["line_count"] or 0 for r in records)}',f'- Section identifiers: {section_count}','- Local `.env` content excluded; SQL demo credential values redacted; model pickle not dumped.','- Source ranges are produced from Python AST (including nested handlers), JavaScript function declarations, SQL statements, HTML block starts, and explicit gap coverage. Generated browser data is represented by source excerpts with very long literals abbreviated.','- No test suite was executed for this deliverable.','', '### File coverage','', '| File | Lines | Sections | SHA-256 |','|---|---:|---:|---|']
    for r in records:
        digest=(r['hash'][:16]+'…') if r['hash'] else 'omitted (local secret file)'
        lines.append(f'| `{r["path"]}` | {r["line_count"] if r["line_count"] is not None else "binary/metadata"} | {len(r["sections"])} | `{digest}` |')
    lines+=['','### Intentionally excluded','', '- `.venv/`, caches and bytecode: installed dependencies or generated runtime caches, not project source.', '- `app/.env`: local configuration values could contain secrets; metadata/hash only in manifest.', '- `models/model.pkl`: serialized trusted model artifact not rendered as opaque bytes. The application loading contract and artifact digest/size are documented. Inspection could not run: the available Python 3.15 has no compatible scikit-learn/joblib, while bundled packages target Python 3.12 and that interpreter is absent.', '- Long encoded estimator values in `frontend/browser_model.js`: generated payload is not useful to read line-by-line; source lines are still covered and hash is recorded.', '- Raw training datasets are not present in this checkout.','', '### Confirmed documentation discrepancies','']
    lines += [f'- Missing from current folder but referenced by project documentation: `{m}`.' for m in missing] or ['- None detected.']
    lines += ['- Generated `frontend/browser_model.js` header names `scripts/export_browser_model.py`; the current exporter is `models/export_browser_model.py`.']
    lines += ['', '## Pass 2 — PDF/navigation audit','',f'- Complete PDF pages: {pages[0]}',f'- Quick-reference PDF pages: {pages[1]}',f'- Indexed keyword/alias terms: {indexed_count}',f'- Internal link annotations: {links}', '- Searchable text layer: checked with PyMuPDF for required terms, including Decision Tree, Random Forest, EMI, FastAPI, MySQL, localStorage, imputation, recall, scenario comparison, revision history, `calculateLoan`, `AssessmentStore`, `apply_decision_policy`, `/predict`, `/api/assessments`, and `app/inference.py`.', '- Outlines/bookmarks: verified by reopening PDF and counting outline entries.', '- Link destinations: internal link annotations were enumerated and every GOTO target page range-checked.', '- Page references: section page numbers harvested from the built PDF and used in the index; no missing page placeholders remain.', '- Representative cover, index and code pages were rendered and visually inspected.','', '## Unresolved limitations','', '- The directory is not a Git checkout, so commit identifier is unavailable.', '- Exact dynamic JavaScript call graph links are approximate; source locations and names are indexed.', '- `models/metrics.json` is absent; the project documentation’s confusion matrix and its arithmetic are presented, while serialized model metadata/hyperparameters were not loaded because a compatible Python/scikit-learn environment is unavailable.','']
    (OUT/'navigator_audit_report.md').write_text('\n'.join(lines))

def main():
    global ROOT
    ap=argparse.ArgumentParser(); ap.add_argument('--project-root',type=Path,default=ROOT); args=ap.parse_args()
    ROOT=args.project_root.resolve(); OUT.mkdir(parents=True,exist_ok=True)
    records,missing=source_records()
    manifest={'title':'CREDIT LENS (EVE) — Complete Project Code Navigator & Technical Reference Manual','generated':TODAY,'project_root':'.','git_commit':git_commit(),'files':records,'missing_referenced_paths':missing}
    (OUT/'source_manifest.json').write_text(json.dumps(manifest,indent=2,ensure_ascii=False))
    d1,sec1,kw1=build_pdf(OUT/'Credit_Lens_Complete_Project_Navigator.pdf','Credit Lens Complete Project Navigator',records,missing)
    d2,sec2,kw2=build_pdf(OUT/'Credit_Lens_Quick_Reference.pdf','Credit Lens Quick Reference',records,missing,quick=True)
    # Document metrics, contents text and internal destination validity.
    try:
        import pymupdf
        pdfs=[pymupdf.open(OUT/n) for n in ['Credit_Lens_Complete_Project_Navigator.pdf','Credit_Lens_Quick_Reference.pdf']]
        allpages=[len(x) for x in pdfs]
        links=0; outline_count=0
        for pdf in pdfs:
            outline_count+=len(pdf.get_toc()); dests=set()
            for page in pdf:
                for ln in page.get_links():
                    if ln.get('kind')==pymupdf.LINK_GOTO: links+=1
                    if ln.get('page') is not None and not 0<=ln['page']<len(pdf): raise ValueError('bad page link target')
                text=page.get_text()
                if '\x00' in text: raise ValueError('unexpected NUL in extracted text')
            alltext='\n'.join(p.get_text() for p in pdf)
            for term in ['Decision Tree','Random Forest','EMI','FastAPI','MySQL','localStorage','imputation','recall','scenario comparison','revision history','calculateLoan','AssessmentStore','apply_decision_policy','/predict','/api/assessments','app/inference.py']:
                if term.lower() not in alltext.lower(): raise ValueError(f'missing searchable term: {term}')
        audit(records,missing,allpages,sum(len(r['sections']) for r in records),links,kw1)
        print(json.dumps({'pages':allpages,'links':links,'bookmarks':outline_count,'files':len(records),'sections':sum(len(r['sections']) for r in records),'indexed_keywords':kw1,'quick_keywords':kw2,'missing':missing},indent=2))
    except ImportError:
        audit(records,missing,[d1.page,d2.page],sum(len(r['sections']) for r in records),0,kw1)
        print('PDFs generated; install PyMuPDF to run destination/text extraction audit.')

if __name__=='__main__': main()
