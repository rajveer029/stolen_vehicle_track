"""Exercise the API using an isolated temporary database."""
import base64
import json
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
import server

temporary=tempfile.TemporaryDirectory()
server.DB=Path(temporary.name)/'app.db'
server.MEDIA=Path(temporary.name)/'media'
server.init()
httpd=ThreadingHTTPServer(('127.0.0.1',0),server.App)
threading.Thread(target=httpd.serve_forever,daemon=True).start()
BASE = 'http://127.0.0.1:'+str(httpd.server_port)
def call(path, body=None, token=None):
    headers={'Content-Type':'application/json'}
    if token: headers['Authorization']='Bearer '+token
    request=urllib.request.Request(BASE+'/api/'+path, data=json.dumps(body).encode() if body is not None else None,headers=headers)
    with urllib.request.urlopen(request) as response: return json.load(response)

email='smoke-'+__import__('secrets').token_hex(4)+'@example.test'
call('register',{'name':'Smoke Citizen','email':email,'password':'SafeTestPassword123!'})
citizen=call('login',{'email':email,'password':'SafeTestPassword123!'})['token']
report_data={'registration':'KHA05ZEK','make':'Vauxhall','model':'Astra','colour':'Blue','theft_date':'2026-11-20','location':'Demo Location A','details':'Smoke test'}
try:
    call('reports',report_data,citizen)
    raise AssertionError('Report without FIR copy was accepted')
except urllib.error.HTTPError as error:
    assert error.code==400
report=call('reports',{**report_data,'fir_mime':'application/pdf','fir_data':base64.b64encode(b'%PDF-1.4\nsmoke FIR').decode()},citizen)
assert len(call('reports',token=citizen))==1
assert (server.MEDIA/call('reports',token=citizen)[0]['evidence']).read_bytes().startswith(b'%PDF-1.4')
call('complaints',{'title':'Test complaint','description':'Delete with account'},citizen)
call('reports/'+str(report['id'])+'/evidence',{'mime':'image/png','data':base64.b64encode(b'\x89PNG\r\n\x1a\n').decode()},citizen)
evidence=call('reports',token=citizen)[0]['evidence']
assert (server.MEDIA/evidence).exists()
assert len(call('reports',token=citizen))==1
officer=call('login',{'email':'officer@vahanraksha.local','password':'OfficerDemo123!'})['token']
request=urllib.request.Request(BASE+'/evidence/'+evidence,headers={'Authorization':'Bearer '+officer})
with urllib.request.urlopen(request) as response: assert response.read().startswith(b'\x89PNG')
log=json.loads((Path(__file__).parent/'web'/'sample-log.json').read_text())
log['video_id']='SMOKE-'+str(report['id'])
log['detections'][0]['candidate_matches'][0]['stolen_vehicle_profile_id']=report['profile_id']
assert call('videos',{'log':log},officer)['alerts_created']==0
assert call('reports/'+str(report['id']),{'status':'Verified'},officer)['alerts_created']==3
video_bytes=(Path(__file__).parent/'web'/'cctv1.mp4').read_bytes()
request=urllib.request.Request(BASE+'/api/demo-upload',data=video_bytes,headers={'Authorization':'Bearer '+officer,'X-Filename':'cctv1.mp4','Content-Type':'video/mp4'})
with urllib.request.urlopen(request) as response: demo=json.load(response)
assert demo['video_id']=='VID-001' and demo['alerts_created']==3
package=call('videos/VID-001',token=officer)
assert package['original']=='VID-001-original.mp4' and package['inference']=='VID-001-inference.mp4'
assert (server.MEDIA/package['original']).read_bytes()==video_bytes
assert (server.MEDIA/package['inference']).exists()
playback=urllib.request.Request(BASE+'/media/'+package['inference'],headers={'Authorization':'Bearer '+officer})
with urllib.request.urlopen(playback) as response:
    assert response.headers['Content-Type']=='video/mp4'
    assert response.read()==(Path(__file__).parent/'backend'/'cctv1inference.mp4').read_bytes()
unknown=urllib.request.Request(BASE+'/api/demo-upload',data=video_bytes,headers={'Authorization':'Bearer '+officer,'X-Filename':'missing.mp4','Content-Type':'video/mp4'})
try:
    urllib.request.urlopen(unknown)
    raise AssertionError('Missing demo package was accepted')
except urllib.error.HTTPError as error:
    assert error.code==404
alerts=call('alerts',token=officer)
own=[a for a in alerts if a['report_id']==report['id']]
assert {a['urgency'] for a in own}=={'Highest urgency','High risk','Low risk'}
assert own[0]['urgency']=='Highest urgency'
alert=own[0]
rto='plate,manufacturer,model,colour\nDEMO003,Maruti,Alto K10,white\nKHA05ZEK,Vauxhall,Astra,Blue\n'
assert call('rto',{'format':'csv','text':rto},officer)['imported']==2
assert call('rto',token=officer)['count']==2
rechecked=call('alerts',token=officer)
changed=next(a for a in rechecked if a['report_id']==report['id'] and a['detection_id']=='DET-004')
assert changed['urgency']=='High risk' and changed['lookup_source']=='Synthetic RTO registry'
call('alerts/'+str(alert['id']),{'action':'Confirmed','note':'Smoke review'},officer)
call('alerts/'+str(alert['id']),{'action':'notify'},officer)
assert len(call('notifications',token=citizen))==1
other_email='other-'+__import__('secrets').token_hex(4)+'@example.test'
call('register',{'name':'Other Citizen','email':other_email,'password':'SafeTestPassword123!'})
other=call('login',{'email':other_email,'password':'SafeTestPassword123!'})['token']
for forbidden in (other,officer):
    try:
        call('reports/'+str(report['id'])+'/delete',{},forbidden)
        raise AssertionError('Non-owner removed report')
    except urllib.error.HTTPError as error: assert error.code==403
assert call('reports/'+str(report['id'])+'/delete',{},citizen)['deleted']
assert not call('reports',token=citizen)
assert not call('reports',token=officer)
assert not call('alerts',token=officer)
assert not call('notifications',token=citizen)
assert not (server.MEDIA/evidence).exists()
assert call('me',token=citizen)['role']=='citizen'
for status in ('Pending verification','Rejected','Monitoring paused','Recovered'):
    extra=call('reports',{**report_data,'fir_mime':'application/pdf','fir_data':base64.b64encode(b'%PDF-1.4\nFIR').decode()},citizen)
    if status!='Pending verification': call('reports/'+str(extra['id']),{'status':status},officer)
    assert call('reports/'+str(extra['id'])+'/delete',{},citizen)['deleted']
assert not call('reports',token=officer)
try:
    call('users/delete',{'email':email,'confirmation':'DELETE'},citizen)
    raise AssertionError('Citizen could delete through officer endpoint')
except urllib.error.HTTPError as error:
    assert error.code==403
deleted=call('users/delete',{'email':email,'confirmation':'DELETE'},officer)
assert deleted['items']=={'reports':0,'complaints':1,'alerts':0}
assert all(a['report_id']!=report['id'] for a in call('alerts',token=officer))
assert len(call('videos',token=officer))==2
assert not (server.MEDIA/evidence).exists()
with server.conn() as db:
    assert db.execute('SELECT count(*) FROM notifications').fetchone()[0]==0
try:
    call('me',token=citizen)
    raise AssertionError('Deleted citizen session remained active')
except urllib.error.HTTPError as error:
    assert error.code==403
print('PASS: demo video upload, precomputed result mapping, alerts, RTO import, review, notification, deletion')
httpd.shutdown()
httpd.server_close()
temporary.cleanup()
