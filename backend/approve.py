import sys
from app.main import get_database
if len(sys.argv)!=2: raise SystemExit('Usage: python approve.py email@example.com')
r=get_database().users.update_one({'email':sys.argv[1].lower(),'role':{'$in':['collector','recycler']}},{'$set':{'status':'active'}})
print('Approved' if r.matched_count else 'Account not found')
