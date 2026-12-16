from pathlib import Path
import secrets
p=Path('.env')
if not p.exists():
    text=Path('.env.example').read_text().replace('PW_ADMIN_TOKEN=\n','PW_ADMIN_TOKEN='+secrets.token_urlsafe(40)+'\n').replace('PW_KEY_PEPPER=\n','PW_KEY_PEPPER='+secrets.token_urlsafe(40)+'\n')
    with p.open('x',encoding='utf-8') as f:f.write(text)
    print('Created local .env with two independent random secrets.')
else:print('Existing .env preserved.')
