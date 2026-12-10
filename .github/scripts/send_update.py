"""Release metadata to FCM, using short-lived GitHub OIDC; no private key."""
import json,os,re,sys
from urllib.parse import urlencode,quote,urlsplit
from urllib.request import Request,urlopen
from urllib.error import HTTPError

REPO='vennesch/Simonator-downloads'
PROJECT='simonator-c853f'
PROVIDER='//iam.googleapis.com/projects/896650031159/locations/global/workloadIdentityPools/simonator-github/providers/releases'
AUDIENCE='https://github.com/'+REPO
ACCOUNT='simonator-updates@'+PROJECT+'.iam.gserviceaccount.com'
TOPIC='simonator-updates-v1'
TAG=re.compile(r'v([0-9]+(?:\.[0-9]+){1,4})-build([1-9][0-9]{0,8})')

def request(url,body=None,token=None):
    headers={'Accept':'application/json','User-Agent':'Simonator-update-notifier'}
    if token:headers['Authorization']='Bearer '+token
    raw=None
    if body is not None:headers['Content-Type']='application/json';raw=json.dumps(body).encode()
    with urlopen(Request(url,data=raw,headers=headers),timeout=20) as response:
        data=response.read(1024*1024+1)
    if len(data)>1024*1024:raise ValueError('Antwoord te groot.')
    return json.loads(data)

def payload(release,latest,validate=False):
    tag=release.get('tag_name','');match=TAG.fullmatch(tag)
    if not match or release.get('draft') or release.get('prerelease') or tag!=latest.get('tag_name'):
        raise ValueError('Alleen de nieuwste gepubliceerde versie mag worden aangekondigd.')
    base='https://github.com/'+REPO+'/releases/download/'+tag+'/'
    assets={x.get('name'):x for x in release.get('assets',[])}
    for name in ('Simonator.apk','Simonator.apk.sha256'):
        asset=assets.get(name,{})
        if asset.get('state')!='uploaded' or asset.get('browser_download_url')!=base+name:raise ValueError('De download is nog niet compleet.')
    if not re.fullmatch(r'sha256:[a-f0-9]{64}',assets['Simonator.apk'].get('digest','')):raise ValueError('APK-controlecode ontbreekt.')
    if not 1024<=assets['Simonator.apk'].get('size',0)<=350*1024*1024:raise ValueError('Ongeldig APK-bestand.')
    return {'validate_only':validate,'message':{'topic':TOPIC,'data':{'type':'simonator_update','tag':tag},
            'android':{'priority':'HIGH','ttl':'604800s','collapse_key':'simonator-update','restricted_package_name':'nl.musica.app'}}}

def send(tag,validate=False):
    if not TAG.fullmatch(tag):raise ValueError('Ongeldige releasetag.')
    release=request('https://api.github.com/repos/'+REPO+'/releases/tags/'+quote(tag,safe=''),token=os.environ.get('GH_TOKEN'))
    latest=request('https://api.github.com/repos/'+REPO+'/releases/latest',token=os.environ.get('GH_TOKEN'))
    message=payload(release,latest,validate)
    base=os.environ['ACTIONS_ID_TOKEN_REQUEST_URL']
    oidc_url=base+('&' if '?' in base else '?')+urlencode({'audience':AUDIENCE})
    oidc=request(oidc_url,token=os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN'])['value']
    sts=request('https://sts.googleapis.com/v1/token',{
        'audience':PROVIDER,'grantType':'urn:ietf:params:oauth:grant-type:token-exchange',
        'requestedTokenType':'urn:ietf:params:oauth:token-type:access_token','scope':'https://www.googleapis.com/auth/cloud-platform',
        'subjectTokenType':'urn:ietf:params:oauth:token-type:jwt','subjectToken':oidc})['access_token']
    access=request('https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/'+ACCOUNT+':generateAccessToken',
                   {'scope':['https://www.googleapis.com/auth/firebase.messaging'],'lifetime':'300s'},token=sts)['accessToken']
    result=request('https://fcm.googleapis.com/v1/projects/'+PROJECT+'/messages:send',message,token=access)
    if not result.get('name'):raise ValueError('Firebase bevestigde het bericht niet.')
    print('Firebase heeft de pushcontrole geaccepteerd.' if validate else 'Updatemelding door Firebase geaccepteerd. Toestelbezorging is afhankelijk van bereikbaarheid en toestemming.')

if __name__=='__main__':
    try:
        event=json.loads(open(os.environ['GITHUB_EVENT_PATH']).read())
        tag=(event.get('release') or {}).get('tag_name') or (event.get('inputs') or {}).get('tag','')
        validate=os.environ.get('DRY_RUN','true')=='true'
        send(tag,validate)
    except HTTPError as error:raise SystemExit('Pushcontrole/verzending mislukt ('+str(urlsplit(error.url).hostname)+' HTTP '+str(error.code)+'). Er wordt niet automatisch opnieuw verstuurd.') from None
    except (ValueError,KeyError,OSError):raise SystemExit('Pushcontrole/verzending mislukt. Controleer publicatie en beperkte Firebase-rechten; gevoelige antwoorden worden niet gelogd.') from None
