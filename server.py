"""AI Home Makeover Studio: local single-user app. Set OPENAI_API_KEY server-side."""
import os, json, uuid, base64, io, sqlite3, re
from pathlib import Path
from dotenv import load_dotenv
from datetime import datetime, timezone
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image as PDFImage, PageBreak
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib import colors
from reportlab.lib.units import inch
from xml.sax.saxutils import escape

ROOT=Path(__file__).resolve().parent
load_dotenv(ROOT / '.env')
DATA=ROOT/'private_data'; DATA.mkdir(exist_ok=True)
MEDIA=DATA/'media'; MEDIA.mkdir(exist_ok=True)
DB=DATA/'projects.sqlite3'
app=FastAPI(title='AI Home Makeover Studio')
app.mount('/static',StaticFiles(directory=ROOT/'static'),name='static')

def connect():
 c=sqlite3.connect(DB); c.row_factory=sqlite3.Row; return c
with connect() as c:
 c.execute('CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, name TEXT, created TEXT)')
 c.execute('CREATE TABLE IF NOT EXISTS rooms (id TEXT PRIMARY KEY, project_id TEXT, name TEXT, type TEXT, details TEXT, analysis TEXT, FOREIGN KEY(project_id) REFERENCES projects(id))')
 c.execute('CREATE TABLE IF NOT EXISTS photos (id TEXT PRIMARY KEY, room_id TEXT, filename TEXT, kind TEXT)')

def obj(row): return dict(row) if row else None

def room_data(c, row):
 r=obj(row); r['details']=json.loads(r['details'] or '{}'); r['analysis']=json.loads(r['analysis'] or '{}')
 r['photos']=[dict(p) for p in c.execute('SELECT id,kind FROM photos WHERE room_id=? ORDER BY rowid',(r['id'],))]
 return r

def require_room(c,rid):
 r=c.execute('SELECT * FROM rooms WHERE id=?',(rid,)).fetchone()
 if not r: raise HTTPException(404,'Room not found')
 return r

def client():
    load_dotenv(ROOT / '.env', override=True)
    if not os.getenv('OPENAI_API_KEY'):
        raise HTTPException(503, 'AI not configured.')
    from openai import OpenAI
    return OpenAI(api_key=os.environ['OPENAI_API_KEY'], timeout=180)

def photo_path(c,pid):
 p=c.execute('SELECT * FROM photos WHERE id=?',(pid,)).fetchone()
 if not p: raise HTTPException(404,'Photo not found')
 return MEDIA/p['filename']

@app.get('/')
def home(): return FileResponse(ROOT/'static'/'index.html')

@app.get('/api/projects')
def projects():
 with connect() as c: return [dict(r) for r in c.execute('SELECT * FROM projects ORDER BY created DESC')]

@app.post('/api/projects')
def create_project(data:dict):
 pid=uuid.uuid4().hex; name=str(data.get('name') or 'My home')[:100]
 with connect() as c: c.execute('INSERT INTO projects VALUES(?,?,?)',(pid,name,datetime.now(timezone.utc).isoformat()))
 return {'id':pid,'name':name}

@app.get('/api/projects/{pid}')
def project(pid:str):
 with connect() as c:
  p=c.execute('SELECT * FROM projects WHERE id=?',(pid,)).fetchone()
  if not p: raise HTTPException(404,'Project not found')
  return {**dict(p),'rooms':[room_data(c,r) for r in c.execute('SELECT * FROM rooms WHERE project_id=? ORDER BY rowid',(pid,))]}

@app.post('/api/projects/{pid}/rooms')
def add_room(pid:str,data:dict):
 with connect() as c:
  if not c.execute('SELECT 1 FROM projects WHERE id=?',(pid,)).fetchone(): raise HTTPException(404,'Project not found')
  rid=uuid.uuid4().hex
  c.execute('INSERT INTO rooms VALUES(?,?,?,?,?,?)',(rid,pid,str(data.get('name') or 'New room')[:80],str(data.get('type') or 'Other')[:50],json.dumps({}),json.dumps({})))
 return {'id':rid}

@app.put('/api/rooms/{rid}')
def update_room(rid:str,data:dict):
 with connect() as c:
  r=require_room(c,rid)
  details=data.get('details',{})
  if not isinstance(details,dict): raise HTTPException(400,'Invalid details')
  c.execute('UPDATE rooms SET name=?, type=?, details=? WHERE id=?',(str(data.get('name',r['name']))[:80],str(data.get('type',r['type']))[:50],json.dumps(details),rid))
 return {'ok':True}

@app.post('/api/rooms/{rid}/photos')
async def upload(rid:str,files:list[UploadFile]=File(...)):
 out=[]
 with connect() as c:
  require_room(c,rid)
  if len(files)>8: raise HTTPException(400,'Upload up to 8 images at once')
  for f in files:
   raw=await f.read(12*1024*1024+1)
   if len(raw)>12*1024*1024: raise HTTPException(413,'Each image must be 12 MB or less')
   try:
    im=Image.open(io.BytesIO(raw)); im.verify()
    im=Image.open(io.BytesIO(raw)); im=ImageOps.exif_transpose(im).convert('RGB')
    if im.width*im.height>24_000_000: raise ValueError('Image too large')
    im.thumbnail((2048,2048))
   except Exception: raise HTTPException(400,'Unsupported or invalid image')
   pid=uuid.uuid4().hex; filename=pid+'.jpg'
   im.save(MEDIA/filename,'JPEG',quality=88,optimize=True)
   c.execute('INSERT INTO photos VALUES(?,?,?,?)',(pid,rid,filename,'before'))
   out.append({'id':pid,'kind':'before'})
 return out

@app.get('/api/photos/{pid}')
def get_photo(pid:str):
 with connect() as c: path=photo_path(c,pid)
 return FileResponse(path,media_type='image/jpeg',headers={'Cache-Control':'private, no-store'})

@app.delete('/api/photos/{pid}')
def delete_photo(pid:str):
 with connect() as c:
  p=c.execute('SELECT * FROM photos WHERE id=?',(pid,)).fetchone()
  if not p: raise HTTPException(404,'Photo not found')
  path=MEDIA/p['filename']
  if p['kind']=='before':
   c.execute("UPDATE rooms SET analysis='{}' WHERE id=?",(p['room_id'],))
  c.execute('DELETE FROM photos WHERE id=?',(pid,))
 if path.exists():
  path.unlink()
 return {'ok':True,'deleted_id':pid}

@app.post('/api/rooms/{rid}/analyse')
def analyse(rid:str):
 ai=client()
 with connect() as c:
  r=require_room(c,rid); pics=c.execute("SELECT * FROM photos WHERE room_id=? AND kind='before' ORDER BY rowid LIMIT 5",(rid,)).fetchall()
  if not pics: raise HTTPException(400,'Upload room photos first')
  details=json.loads(r['details'] or '{}')
  inputs=[{'type':'input_text','text':f"Analyse these real photographs of a {r['type']} named {r['name']}. User details: {json.dumps(details)}. Return ONLY valid JSON with keys: observed (list of verifiable visual facts), architectural_features (list), geometry_notes (list), existing_furniture (list), opportunities (list), uncertainties (list), safety_checks (list). Distinguish observed facts from assumptions. Never infer exact dimensions, orientations, structural safety, electrical ratings or ventilation performance from images. Indian home context, no prescriptive Vastu unless requested. Do not identify people."}]
  for p in pics:
   data=base64.b64encode((MEDIA/p['filename']).read_bytes()).decode()
   inputs.append({'type':'input_image','image_url':'data:image/jpeg;base64,'+data})
 try:
  result=ai.responses.create(model=os.getenv('OPENAI_VISION_MODEL','gpt-4.1-mini'),input=[{'role':'user','content':inputs}])
  text=result.output_text.strip(); text=re.sub(r'^```(?:json)?\s*|\s*```$','',text)
  parsed=json.loads(text)
 except Exception as e: raise HTTPException(502,'AI analysis failed: '+str(e)[:250])
 with connect() as c: c.execute('UPDATE rooms SET analysis=? WHERE id=?',(json.dumps(parsed),rid))
 return parsed

STYLE_NAMES={'Warm minimal','Contemporary Indian','Scandinavian','Modern luxury','Japandi','Traditional Indian','Coastal','Industrial'}
TIERS={'Economical':0.65,'Mid-range':1.0,'Premium':1.65}
# Planning allowances, NOT live vendor quotes. Rupees per item, indicative only.
BASE_ITEMS={
 'Living Room':[('Wall paint and preparation',18000),('Lighting improvements',12000),('Soft furnishings',15000),('Storage and organisation',18000),('Decor and plants',7000)],
 'Bedroom':[('Wall paint and preparation',12000),('Bedding and textiles',12000),('Task and ambient lighting',8000),('Storage improvements',18000),('Curtains and window treatment',7000)],
 'Kitchen':[('Cabinet refinishing and hardware',28000),('Organisers and storage',14000),('Task lighting',7000),('Wall and backsplash refresh',12000),('Accessories',5000)]}

def shopping(room_type,tier):
 base=BASE_ITEMS.get(room_type,[('Wall treatment',15000),('Lighting',10000),('Storage',15000),('Furniture and textiles',25000),('Decor',7000)])
 mult=TIERS.get(tier,1.0)
 return [{'item':name,'estimate_inr':int(round(amount*mult/500)*500),'note':'Indicative planning allowance; verify local supplier quotes and measurements'} for name,amount in base]

@app.post('/api/rooms/{rid}/design')
def design(rid:str,data:dict):
 ai=client()
 style=str(data.get('style','Warm minimal'))
 tier=str(data.get('tier','Mid-range'))
 if style not in STYLE_NAMES or tier not in TIERS: raise HTTPException(400,'Invalid style or tier')
 with connect() as c:
  r=require_room(c,rid)
  p=c.execute("SELECT * FROM photos WHERE room_id=? AND kind='before' ORDER BY rowid LIMIT 1",(rid,)).fetchone()
  if not p: raise HTTPException(400,'Upload a photograph first')
  details=json.loads(r['details'] or '{}'); analysis=json.loads(r['analysis'] or '{}')
  prompt=(f"Photorealistic interior design EDIT of this exact existing {r['type']} photographed from this camera position. "
    f"Style: {style}. Room preferences: {json.dumps(details)}. Verified analysis: {json.dumps(analysis)[:3500]}. "
    "Preserve exact camera perspective, wall and ceiling positions, room proportions, door and window locations, openings, existing floor geometry and fixed cabinetry unless explicitly asked to change them. "
    "Keep any furniture the user asks to retain. Improve colour palette, surfaces, lighting, decluttering, furnishings and storage in a realistic Indian home. "
    "Do not invent windows or alter architectural layout. Respect access paths, ventilation, and practical use. "
    "Do not add text, watermarks, labels, floor plans or split-screen comparisons. "
    "This is a conceptual visual, not a measured architectural rendering.")
 try:
  with open(MEDIA/p['filename'],'rb') as image:
   result=ai.images.edit(model="gpt-image-2", image=image, prompt=prompt, size="1536x1024", quality="medium")
  binary=base64.b64decode(result.data[0].b64_json)
  image=Image.open(io.BytesIO(binary)).convert('RGB')
 except Exception as e: raise HTTPException(502,'Image edit failed: '+str(e)[:250])
 pid=uuid.uuid4().hex; filename=pid+'.jpg'; image.save(MEDIA/filename,quality=90)
 with connect() as c: c.execute('INSERT INTO photos VALUES(?,?,?,?)',(pid,rid,filename,'after'))
 return {'id':pid,'kind':'after','style':style,'tier':tier,'shopping':shopping(r['type'],tier),'disclaimer':'AI concept. Architecture may not be perfectly preserved. Validate dimensions and technical feasibility on site.'}

@app.get('/api/rooms/{rid}/budget')
def budget(rid:str,tier:str='Mid-range'):
 with connect() as c: r=require_room(c,rid)
 items=shopping(r['type'],tier)
 return {'tier':tier,'items':items,'subtotal_inr':sum(i['estimate_inr'] for i in items),'contingency_inr':round(sum(i['estimate_inr'] for i in items)*0.15),'note':'Illustrative INR allowances, not current market quotations; excludes structural work and unknown labour/site conditions.'}

@app.get('/api/projects/{pid}/report.pdf')
def report(pid:str):
 p=project(pid); buffer=io.BytesIO(); doc=SimpleDocTemplate(buffer,pagesize=(595,842),rightMargin=42,leftMargin=42,topMargin=42,bottomMargin=42)
 styles=getSampleStyleSheet(); story=[Paragraph('AI Home Makeover Studio',styles['Title']),Paragraph(escape(p['name']),styles['Heading2']),Paragraph('Concept design report | Generated '+datetime.now().strftime('%d %b %Y'),styles['Normal']),Spacer(1,15)]
 for idx,r in enumerate(p['rooms']):
  if idx: story.append(PageBreak())
  story.append(Paragraph(escape(r['name'])+' | '+escape(r['type']),styles['Heading1']))
  d=r['details']; story.append(Paragraph('Preferences: '+escape(json.dumps(d,ensure_ascii=True)[:900]),styles['Normal']))
  before=next((x for x in r['photos'] if x['kind']=='before'),None)
  after=next((x for x in reversed(r['photos']) if x['kind']=='after'),None)
  with connect() as c:
   for label,photo in [('Original photograph',before),('AI makeover concept',after)]:
    if photo:
     story.append(Spacer(1,10));story.append(Paragraph(label,styles['Heading3']))
     path=photo_path(c,photo['id']); im=Image.open(path); w,h=im.size; factor=min(490/w,260/h)
     story.append(PDFImage(str(path),width=w*factor,height=h*factor))
  for heading,key in [('Observed features','observed'),('Opportunities','opportunities'),('Uncertainties','uncertainties'),('Safety checks','safety_checks')]:
   vals=r['analysis'].get(key,[])
   if vals:
    story.append(Paragraph(heading,styles['Heading3']))
    for v in vals[:8]: story.append(Paragraph('- '+escape(str(v)),styles['Normal']))
  tier=d.get('tier','Mid-range'); items=shopping(r['type'],tier); total=sum(x['estimate_inr'] for x in items)
  story.append(Spacer(1,10));story.append(Paragraph('Indicative shopping and work allowances ('+escape(tier)+')',styles['Heading3']))
  table=Table([['Item','INR allowance']]+[[x['item'],f"Rs. {x['estimate_inr']:,}"] for x in items]+[['Subtotal',f'Rs. {total:,}'],['15% contingency',f'Rs. {round(total*.15):,}']],colWidths=[360,130])
  table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#e4eee8')),('BOTTOMPADDING',(0,0),(-1,-1),7),('TOPPADDING',(0,0),(-1,-1),7),('LINEBELOW',(0,0),(-1,0),.5,colors.grey)]));story.append(table)
  story.append(Spacer(1,10));story.append(Paragraph('Important: AI visuals are conceptual, not measured drawings. Cost allowances are illustrative, not supplier quotes. Confirm dimensions, structure, ventilation, electrical load, gas safety, local rules and installation feasibility with qualified professionals.',styles['Normal']))
 if not p['rooms']: story.append(Paragraph('Add rooms to generate a room-wise report.',styles['Normal']))
 doc.build(story);buffer.seek(0)
 return StreamingResponse(buffer,media_type='application/pdf',headers={'Content-Disposition':'attachment; filename="AI-Home-Makeover-Report.pdf"'})

@app.post('/api/starter')
def starter():
 with connect() as c:
  p=c.execute("SELECT * FROM projects WHERE name='My Home - Starter Photos'").fetchone()
  if p: return {'id':p['id']}
 pid=create_project({'name':'My Home - Starter Photos'})['id']
 seeds=[('Living & Dining','Living Room','Current  Living Room.jpeg',{}),('Bedroom','Bedroom','Current Bedroom 14 X 12.jpeg',{'dimensions':'14 x 12 (units unconfirmed; from filename)'}),('Kitchen','Kitchen','Current Kitchen 12 X 8.jpeg',{'dimensions':'12 x 8 (units unconfirmed; from filename)'})]
 with connect() as c:
  for name,typ,file,details in seeds:
   rid=uuid.uuid4().hex;c.execute('INSERT INTO rooms VALUES(?,?,?,?,?,?)',(rid,pid,name,typ,json.dumps(details),json.dumps({})))
   source=ROOT/'starter'/file
   if source.exists():
    photo=uuid.uuid4().hex; dest=photo+'.jpg';Image.open(source).convert('RGB').save(MEDIA/dest,quality=90)
    c.execute('INSERT INTO photos VALUES(?,?,?,?)',(photo,rid,dest,'before'))
 return {'id':pid}
