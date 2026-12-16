import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from pydantic import BaseModel, Field, ConfigDict
from pymongo import MongoClient, ASCENDING
from pymongo.errors import DuplicateKeyError, PyMongoError
from pwdlib import PasswordHash

BASE_DIR = Path(__file__).resolve().parents[1]
load_dotenv(BASE_DIR / ".env")

app = FastAPI(title="Waste Setu API", version="2.0.0", description="Waste Setu authentication and application API")
origins = [x.strip() for x in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if x.strip()]
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

security = HTTPBearer(auto_error=False)
password_hash = PasswordHash.recommended()
_clients = []

@__import__("functools").lru_cache(maxsize=1)
def get_database():
    uri = os.getenv("MONGODB_URI", "").strip()
    if not uri:
        raise HTTPException(status_code=503, detail="MongoDB is not configured. Add MONGODB_URI in backend/.env and restart the API.")
    try:
        client = MongoClient(uri, serverSelectionTimeoutMS=5000)
        client.admin.command("ping")
        _clients.append(client)
        db = client[os.getenv("MONGODB_DATABASE", "setu")]
        db.users.create_index([("email", ASCENDING)], unique=True)
        db.users.create_index([("phone", ASCENDING)], unique=True, sparse=True)
        return db
    except PyMongoError:
        raise HTTPException(status_code=503, detail="Could not connect to MongoDB. Check MONGODB_URI and network access.")

def public_user(doc):
    return {
        "id": str(doc["_id"]), "full_name": doc["full_name"], "email": doc["email"],
        "phone": doc.get("phone", ""), "role": doc["role"], "status": doc.get("status", "active"),
        "profile": doc.get("profile", {})
    }

def make_token(user_id: str, role: str):
    secret = os.getenv("JWT_SECRET_KEY", "").strip()
    if len(secret) < 32:
        raise HTTPException(status_code=503, detail="JWT_SECRET_KEY is missing or too short. Set a random secret of at least 32 characters in backend/.env.")
    expiry = datetime.now(timezone.utc) + timedelta(minutes=int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "10080")))
    return jwt.encode({"sub": user_id, "role": role, "exp": expiry}, secret, algorithm=os.getenv("JWT_ALGORITHM", "HS256"))

def current_user(credentials: Optional[HTTPAuthorizationCredentials] = Depends(security)):
    if not credentials:
        raise HTTPException(status_code=401, detail="Sign in is required.")
    secret = os.getenv("JWT_SECRET_KEY", "").strip()
    try:
        payload = jwt.decode(credentials.credentials, secret, algorithms=[os.getenv("JWT_ALGORITHM", "HS256")])
        user_id = payload.get("sub")
        if not user_id:
            raise ValueError("Missing subject")
        from bson import ObjectId
        db = get_database()
        user = db.users.find_one({"_id": ObjectId(user_id)})
        if not user:
            raise HTTPException(status_code=401, detail="Account no longer exists.")
        return user
    except HTTPException:
        raise
    except (JWTError, ValueError, Exception):
        raise HTTPException(status_code=401, detail="Your session is invalid or expired. Please sign in again.")

class RegisterInput(BaseModel):
    model_config = ConfigDict(extra="ignore")
    full_name: str = Field(min_length=2, max_length=100)
    email: str = Field(min_length=5, max_length=254)
    phone: str = Field(min_length=7, max_length=20)
    password: str = Field(min_length=8, max_length=128)
    role: str
    address: Optional[str] = Field(default="", max_length=500)
    service_area: Optional[str] = Field(default="", max_length=200)
    vehicle_type: Optional[str] = Field(default="", max_length=60)
    business_name: Optional[str] = Field(default="", max_length=160)
    business_type: Optional[str] = Field(default="", max_length=100)
    gst_number: Optional[str] = Field(default="", max_length=30)

class LoginInput(BaseModel):
    email: str
    password: str

@app.on_event("startup")
def startup():
    # Create indexes only when the database is configured; API can still start without it.
    if os.getenv("MONGODB_URI", "").strip():
        try:
            get_database()
        except HTTPException:
            pass

@app.get("/")
def root():
    return {"name": "Waste Setu API", "status": "running", "version": "2.0.0"}

@app.get("/api/health")
def health():
    result = {"api": "ok", "mongodb": "not_configured"}
    if os.getenv("MONGODB_URI", "").strip():
        try:
            get_database().command("ping")
            result["mongodb"] = "connected"
        except HTTPException:
            result["mongodb"] = "connection_error"
    return result

@app.get("/api/config/public")
def public_config():
    return {
        "osm_tile_url": os.getenv("OSM_TILE_URL", "https://tile.openstreetmap.org/{z}/{x}/{y}.png"),
        "nominatim_base_url": os.getenv("NOMINATIM_BASE_URL", "https://nominatim.openstreetmap.org"),
        "osrm_base_url": os.getenv("OSRM_BASE_URL", "https://router.project-osrm.org"),
        "groq_configured": bool(os.getenv("GROQ_API_KEY", "").strip()),
        "google_maps_optional": bool(os.getenv("GOOGLE_MAPS_API_KEY", "").strip())
    }

@app.post("/api/auth/register", status_code=status.HTTP_201_CREATED)
def register(data: RegisterInput):
    role = data.role.lower().strip()
    if role not in {"household", "collector", "recycler"}:
        raise HTTPException(status_code=422, detail="Choose Household, Collector or Recycler.")
    email = data.email.lower().strip()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise HTTPException(status_code=422, detail="Enter a valid email address.")
    if not re.fullmatch(r"[+0-9() .-]{7,20}", data.phone.strip()):
        raise HTTPException(status_code=422, detail="Enter a valid phone number.")
    if role == "household" and not data.address.strip():
        raise HTTPException(status_code=422, detail="Pickup address is required.")
    if role == "collector" and (not data.service_area.strip() or not data.vehicle_type.strip()):
        raise HTTPException(status_code=422, detail="Collector service area and vehicle type are required.")
    if role == "recycler" and (not data.business_name.strip() or not data.business_type.strip() or not data.address.strip()):
        raise HTTPException(status_code=422, detail="Recycler business name, type and facility address are required.")
    profile = {}
    if role == "household":
        profile = {"address": data.address.strip()}
    elif role == "collector":
        profile = {"service_area": data.service_area.strip(), "vehicle_type": data.vehicle_type.strip()}
    else:
        profile = {"business_name": data.business_name.strip(), "business_type": data.business_type.strip(), "gst_number": data.gst_number.strip(), "address": data.address.strip()}
    make_token("configuration-check", role)
    db = get_database()
    doc = {
        "full_name": data.full_name.strip(), "email": email, "phone": data.phone.strip(),
        "password_hash": password_hash.hash(data.password), "role": role, "profile": profile,
        "status": "pending_verification" if role in {"collector", "recycler"} else "active",
        "created_at": datetime.now(timezone.utc), "updated_at": datetime.now(timezone.utc)
    }
    try:
        result = db.users.insert_one(doc)
    except DuplicateKeyError:
        raise HTTPException(status_code=409, detail="An account with this email or phone already exists.")
    doc["_id"] = result.inserted_id
    return {"access_token": make_token(str(result.inserted_id), role), "token_type": "bearer", "user": public_user(doc)}

@app.post("/api/auth/login")
def login(data: LoginInput):
    email = data.email.lower().strip()
    db = get_database()
    user = db.users.find_one({"email": email})
    if not user or not password_hash.verify(data.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Incorrect email or password.")
    return {"access_token": make_token(str(user["_id"]), user["role"]), "token_type": "bearer", "user": public_user(user)}

@app.get("/api/auth/me")
def me(user=Depends(current_user)):
    return {"user": public_user(user)}


from uuid import uuid4
from fastapi import UploadFile, File
from typing import Literal

class Pickup(BaseModel):
    category: Literal['Plastic','Paper & Cardboard','Glass','Metal','Mixed Waste','Non-recyclable']
    kg: float = Field(gt=0, le=10000)
    address: str = Field(min_length=3)
    slot: str = Field(min_length=5)
    recycler_id: str

@app.get('/api/recyclers')
def recyclers(user=Depends(current_user)):
    return {'items':[{'id':str(x['_id']),'full_name':x['profile'].get('business_name','Recycler'),'profile':{'business_name':x['profile'].get('business_name','Recycler')}} for x in get_database().users.find({'role':'recycler','status':'active'})]}


class Action(BaseModel):
    action: str
    rate: Optional[float] = Field(default=None, ge=0, le=100000)
    weight: Optional[float] = Field(default=None, gt=0, le=10000)
    method: Optional[Literal['cash','upi']] = None
    reference: Optional[str] = Field(default=None,max_length=100)

def owned(pid,user):
    uid=str(user['_id'])
    field={'household':'user_id','collector':'collector_id','recycler':'recycler_id'}[user['role']]
    doc=get_database().pickup_requests.find_one({'id':pid,field:uid},{'_id':0})
    if not doc: raise HTTPException(404,'Request not found')
    return doc

@app.get('/api/pickups')
def pickups(user=Depends(current_user)):
    uid=str(user['_id']); role=user['role']
    q={'user_id':uid} if role=='household' else {'recycler_id':uid} if role=='recycler' else {'$or':[{'collector_id':uid},{'status':'ready','collector_id':None}]}
    items=list(get_database().pickup_requests.find(q,{'_id':0}).sort('created_at',-1).limit(100))
    for item in items:
        if role=='collector' and item['status']=='ready': item['address']='Address available after acceptance'
        st=item['status']
        other=item.get('offer_by','household')!=role
        actions=[]
        if role=='household':
            if st in ('requested','negotiating'): actions=(['agree','offer'] if other else [])+['cancel']
            elif st=='ready': actions=['cancel']
            elif st=='payment_reported': actions=['confirm']
        elif user.get('status')=='active':
            if role=='collector': actions={'ready':['accept'],'accepted':['collect'],'collected':['deliver']}.get(st,[])
            elif role=='recycler':
                if st in ('requested','negotiating'): actions=(['agree','offer'] if other else [])+['reject']
                else: actions={'delivered':['verify'],'verified':['pay']}.get(st,[])
        item['available_actions']=actions
    return {'items':items}

@app.post('/api/pickups')
def create_pickup(data:Pickup,user=Depends(current_user)):
    from bson import ObjectId
    if user['role']!='household': raise HTTPException(403,'Household account required')
    db=get_database()
    if not ObjectId.is_valid(data.recycler_id) or not db.users.find_one({'_id':ObjectId(data.recycler_id),'role':'recycler','status':'active'}): raise HTTPException(422,'Choose an approved recycler')
    doc=data.model_dump(); doc.update(id=str(uuid4()),user_id=str(user['_id']),collector_id=None,status='requested',created_at=datetime.now(timezone.utc).isoformat(),tokens=0,rate=PRICES[data.category],offer_by='household')
    db.pickup_requests.insert_one(doc.copy()); return doc

@app.post('/api/pickups/{pid}/action')
def transition(pid:str,data:Action,user=Depends(current_user)):
    uid=str(user['_id']); role=user['role']; db=get_database(); a=data.action
    if role!='household' and user.get('status')!='active': raise HTTPException(403,'Approval required')
    doc=db.pickup_requests.find_one({'id':pid},{'_id':0})
    if not doc: raise HTTPException(404,'Request not found')
    field={'household':'user_id','collector':'collector_id','recycler':'recycler_id'}[role]
    q={'id':pid,'status':doc['status']}
    if a=='accept' and role=='collector': q['collector_id']=None
    else:
        if doc.get(field)!=uid: raise HTTPException(403,'Not your request')
        q[field]=uid
    st=doc['status']; changes={}
    if a=='offer' and role in ('household','recycler') and st in ('requested','negotiating') and data.rate is not None and doc.get('offer_by','household')!=role:
        changes={'status':'negotiating','rate':round(data.rate,2),'offer_by':role}
    elif a=='agree' and role in ('household','recycler') and st in ('requested','negotiating') and doc.get('offer_by','household')!=role:
        changes={'status':'ready','rate':doc.get('rate',PRICES[doc['category']])}
    elif a=='reject' and role=='recycler' and st in ('requested','negotiating'): changes={'status':'cancelled'}
    elif a=='cancel' and role=='household' and st in ('requested','negotiating','ready'): changes={'status':'cancelled'}
    elif a=='accept' and role=='collector' and st=='ready': changes={'status':'accepted','collector_id':uid}
    elif a=='collect' and role=='collector' and st=='accepted': changes={'status':'collected'}
    elif a=='deliver' and role=='collector' and st=='collected': changes={'status':'delivered'}
    elif a=='verify' and role=='recycler' and st=='delivered' and data.weight is not None:
        changes={'status':'verified','actual_kg':data.weight,'amount':round(data.weight*doc.get('rate',PRICES[doc['category']]),2)}
    elif a=='pay' and role=='recycler' and st=='verified' and data.method and (data.method=='cash' or data.reference):
        changes={'status':'payment_reported','payment_method':data.method,'payment_reference':data.reference or ''}
    elif a=='confirm' and role=='household' and st=='payment_reported':
        changes={'status':'completed','tokens':int(doc['actual_kg']*100) if doc['category'] not in ('Mixed Waste','Non-recyclable') else 0}
    else: raise HTTPException(409,'Action not available for this request')
    if st in ('requested','negotiating'):
        q['offer_by']=doc.get('offer_by') if 'offer_by' in doc else {'$exists':False}
        q['rate']=doc.get('rate') if 'rate' in doc else {'$exists':False}
    event={'action':a,'role':role,'at':datetime.now(timezone.utc).isoformat(),**changes}
    if not db.pickup_requests.update_one(q,{'$set':changes,'$push':{'timeline':event}}).modified_count: raise HTTPException(409,'Status changed; refresh')
    return changes

@app.get('/api/dashboard/summary')
def summary(user=Depends(current_user)):
    uid=str(user['_id']); field={'household':'user_id','collector':'collector_id','recycler':'recycler_id'}[user['role']]
    items=list(get_database().pickup_requests.find({field:uid})); done=[x for x in items if x['status']=='completed']
    return {'recycled_kg':sum(x.get('actual_kg',x['kg']) for x in done),'reward_tokens':sum(x.get('tokens',0) for x in done) if user['role']=='household' else 0,'completed_pickups':len(done),'active_pickups':sum(x['status'] not in ['completed','cancelled'] for x in items)}

class ProfileEdit(BaseModel):
    full_name: str = Field(min_length=2,max_length=100)
    phone: str = Field(min_length=7,max_length=20)
    profile: dict[str,str]

@app.post('/api/profile')
def edit_profile(data:ProfileEdit,user=Depends(current_user)):
    allowed={'address','upi_id'} if user['role']=='household' else {'service_area','vehicle_type'} if user['role']=='collector' else {'address','business_name','business_type','gst_number'}
    fields={'full_name':data.full_name,'phone':data.phone}
    for k,v in data.profile.items():
        if k in allowed: fields['profile.'+k]=v[:500]
    try: get_database().users.update_one({'_id':user['_id']},{'$set':fields})
    except DuplicateKeyError: raise HTTPException(409,'Phone already registered')
    return {'user':public_user(get_database().users.find_one({'_id':user['_id']}))}

@app.post('/api/profile/photo')
async def profile_photo(file:UploadFile=File(...),user=Depends(current_user)):
    raw=await file.read(1024*1024+1)
    if len(raw)>1024*1024 or not raw or file.content_type not in ('image/jpeg','image/png'): raise HTTPException(422,'Choose JPEG or PNG below 1 MB')
    get_database().users.update_one({'_id':user['_id']},{'$set':{'profile.photo':base64.b64encode(raw).decode()}})
    return {'ok':True}

@app.get('/api/pickups/{pid}/payment')
def payment_details(pid:str,user=Depends(current_user)):
    from bson import ObjectId
    doc=owned(pid,user)
    if doc['status'] not in ('verified','payment_reported','completed'): raise HTTPException(409,'Weight not verified')
    recipient=get_database().users.find_one({'_id':ObjectId(doc['user_id'])})
    return {'upi_id':recipient.get('profile',{}).get('upi_id',''),'name':recipient['full_name'],'amount':doc.get('amount',0)}

@app.post('/api/pickups/{pid}/tracking')
def tracking_update(pid:str,data:dict,user=Depends(current_user)):
    doc=owned(pid,user)
    if user['role']!='collector' or doc['status'] not in ('accepted','collected'): raise HTTPException(403,'Active collector only')
    loc=Location(**data).model_dump(); loc['at']=datetime.now(timezone.utc).isoformat()
    get_database().pickup_requests.update_one({'id':pid,'collector_id':str(user['_id']),'status':doc['status']},{'$set':{'tracking':loc}})
    return {'ok':True}

@app.get('/api/pickups/{pid}/tracking')
def tracking_get(pid:str,user=Depends(current_user)):
    from bson import ObjectId
    doc=owned(pid,user); recycler=get_database().users.find_one({'_id':ObjectId(doc['recycler_id'])})
    return {'tracking':doc.get('tracking'),'destination':recycler.get('location'),'status':doc['status']}

@app.get('/api/pickups/{pid}/invoice')
def invoice(pid:str,user=Depends(current_user)):
    from reportlab.pdfgen import canvas
    from io import BytesIO
    from fastapi.responses import Response
    doc=owned(pid,user)
    if doc['status']!='completed': raise HTTPException(409,'Complete payment first')
    buf=BytesIO(); c=canvas.Canvas(buf); c.setFont('Helvetica-Bold',22); c.drawString(50,790,'Waste Setu - Transaction receipt'); c.setFont('Helvetica',12)
    for i,line in enumerate([f"Reference: {pid}",f"Category: {doc['category']}",f"Verified weight: {doc.get('actual_kg',doc['kg'])} kg",f"Rate: INR {doc.get('rate','N/A')}",f"Amount: INR {doc.get('amount','N/A')}",f"Payment: {doc.get('payment_method','Legacy')}",f"Tokens: {doc.get('tokens',0)}","Not a GST tax invoice. Payment manually confirmed."]): c.drawString(50,750-i*28,line)
    c.save(); return Response(buf.getvalue(),media_type='application/pdf',headers={'Content-Disposition':f'attachment; filename=receipt-{pid}.pdf'})

class Chat(BaseModel):
    message:str=Field(min_length=1,max_length=4000)
    language:Literal['English','Hindi','Marathi']='English'

from groq import Groq
import base64, json
from functools import lru_cache
from starlette.concurrency import run_in_threadpool

@lru_cache(maxsize=1)
def groq_client():
    key=os.getenv('GROQ_API_KEY','').strip()
    if not key: raise HTTPException(503,'Configure GROQ_API_KEY')
    return Groq(api_key=key,timeout=30,max_retries=0)

@app.post('/api/chat')
def chat(data:Chat,user=Depends(current_user)):
    try:
        r=groq_client().chat.completions.create(model=os.getenv('GROQ_CHAT_MODEL','openai/gpt-oss-120b'),messages=[{'role':'system','content':f'You are a dry waste recycling assistant. Answer in {data.language}. Never invent transaction status or prices.'},{'role':'user','content':data.message}])
        return {'reply':r.choices[0].message.content}
    except HTTPException: raise
    except Exception as e: raise HTTPException(429 if getattr(e,'status_code',0)==429 else 502,'AI request failed; check model and quota')

@app.post('/api/ai/identify')
async def identify(file:UploadFile=File(...),user=Depends(current_user)):
    if file.content_type not in ['image/jpeg','image/png','image/webp']: raise HTTPException(415,'Upload JPEG, PNG or WebP')
    content=await file.read(3*1024*1024+1)
    if not content or len(content)>3*1024*1024: raise HTTPException(413,'Choose a nonempty image below 3 MB')
    try:
        r=await run_in_threadpool(groq_client().chat.completions.create,model=os.getenv('GROQ_VISION_MODEL','qwen/qwen3.8-27b'),messages=[{'role':'user','content':[{'type':'text','text':'Identify household dry waste. Return only JSON with item, category, confidence (0-100 estimate). Categories: Plastic, Paper & Cardboard, Glass, Metal, Mixed Waste, Non-recyclable. Organic or wet waste is Non-recyclable.'},{'type':'image_url','image_url':{'url':f'data:{file.content_type};base64,'+base64.b64encode(content).decode()}}]}])
        raw=r.choices[0].message.content or ''
        d=json.loads(raw[raw.index('{'):raw.rindex('}')+1]); cat=d.get('category','Non-recyclable'); cat=cat if cat in PRICES else 'Non-recyclable'; conf=max(0,min(100,float(d['confidence'])))
        return {'category':cat,'confidence':conf,'price_per_kg':PRICES[cat],'reply':f"{d.get('item','Waste')} — {cat} | estimated match {conf}% | INR {PRICES[cat]}/kg. Confirm manually."}
    except HTTPException: raise
    except Exception as e: raise HTTPException(429 if getattr(e,'status_code',0)==429 else 502,'Image analysis failed; check model, image and quota')

PRICES={'Plastic':15,'Paper & Cardboard':12,'Glass':5,'Metal':35,'Mixed Waste':4,'Non-recyclable':0}

class Location(BaseModel):
    lat:float=Field(ge=-90,le=90)
    lng:float=Field(ge=-180,le=180)

@app.post('/api/location')
def location(data:Location,user=Depends(current_user)):
    get_database().users.update_one({'_id':user['_id']},{'$set':{'location':data.model_dump()}})
    return {'ok':True}

@app.get('/api/stations')
def stations(user=Depends(current_user)):
    return {'items':[{'name':x['profile'].get('business_name',x['full_name']),'address':x['profile'].get('address',''),'location':x['location']} for x in get_database().users.find({'role':'recycler','status':'active','location':{'$exists':True}})]}
