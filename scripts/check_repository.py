"""Check the source distribution before publishing. No network or private inputs."""
import json
from pathlib import Path
import re
import sys

ROOT=Path(__file__).resolve().parents[1]
EXCLUDED={'.git','.venv','__pycache__','.pytest_cache','build','dist'}
bad=[]
for path in ROOT.rglob('*'):
    rel=path.relative_to(ROOT)
    if any(x in EXCLUDED or x.endswith('.egg-info') for x in rel.parts) or not path.is_file():
        continue
    if path.is_symlink() or not (path.suffix in {'.md','.py','.sh','.toml'} or str(rel) in {
        '.gitattributes','.gitignore','config/local.env.example',
        'src/size_validation/dashboard.html','src/size_validation/fields.json'}):
        bad.append(str(rel))
        continue
    text=path.read_text(encoding='utf-8')
    if re.search(r'/(?:Users|Volumes|home)/[^/\s]+/|gh[pousr]_[A-Za-z0-9]{24,}|BEGIN [A-Z ]*PRIVATE KEY-----|\b\d{15,}\b',text):
        bad.append(str(rel))
    if path.suffix=='.md':
        for link in re.findall(r'\]\(([^)]+)\)',text):
            if '://' not in link and not (path.parent/link).exists():
                bad.append(link)
registry=json.loads((ROOT/'src/size_validation/fields.json').read_text())
if any(set(row)!={'code','kind','name'} for row in registry):
    bad.append('registry')
if bad:
    sys.exit('Проверить файлы '+str(bad))
print('Состав исходников и ссылки проверены')
