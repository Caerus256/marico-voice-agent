"""Build a public source ZIP from an explicit allowlist, rejecting known credentials.

Run from the project directory: python scripts/package_submission.py
This never creates a remote repository or publishes anything.
"""
from __future__ import annotations
import hashlib
import json
import math
from pathlib import Path
import re
import zipfile

ROOT=Path(__file__).resolve().parents[1]
DEST=ROOT/'deliverables/submission'
ROOT_FILES=('.gitignore','.env.example','README.md','requirements.txt','requirements-indicf5.txt','run.sh','Marico_Synthetic_Data.xlsx')
SOURCE_PATTERNS={'app':('*.py','system_prompt.txt'), 'frontend':('*.js','*.css','*.html','*.woff2','*-OFL.txt')}
SCRIPT_FILES=('setup_indicf5.sh','download_indicf5.py','prepare_f5_runtime.py','indicf5_worker.py','build_submission.cjs','package_submission.py')
SUBMISSION_FILES=('Solution.pdf','Scalability.pdf','deck_facts.json')


def public_files(root=ROOT):
    files=[root/name for name in ROOT_FILES if (root/name).is_file()]
    for folder, patterns in SOURCE_PATTERNS.items():
        for pattern in patterns:
            for file in (root/folder).rglob(pattern):
                if file.is_file() and '__pycache__' not in file.parts:
                    files.append(file)
    files.extend(root/'scripts'/name for name in SCRIPT_FILES if (root/'scripts'/name).is_file())
    prompts=root/'assets/indicf5_prompts'
    files.extend(p for p in prompts.glob('*') if p.is_file() and p.suffix in ('.txt','.wav'))
    for name in SUBMISSION_FILES:
        file=root/'deliverables/submission'/name
        if file.is_file():
            files.append(file)
    return sorted(set(files),key=lambda p:str(p.relative_to(root)))


def _env_secrets(root):
    path=root/'.env'
    if not path.exists():return set()
    values=set()
    for line in path.read_text().splitlines():
        if '=' not in line or line.lstrip().startswith('#'):continue
        key,value=line.split('=',1);value=value.strip().strip('"\'')
        if any(word in key.upper() for word in ('KEY','TOKEN','SECRET','PASSWORD')) and len(value)>=12:
            values.add(value.encode())
    return values


def assert_no_secrets(files,root=ROOT):
    known=_env_secrets(root)
    problems=[]
    for file in files:
        blobs=[file.read_bytes()]
        if file.suffix in ('.xlsx','.pptx'):
            with zipfile.ZipFile(file) as archive:
                blobs.extend(archive.read(name) for name in archive.namelist() if name.endswith(('.xml','.rels','.txt')))
        for blob in blobs:
            found=any(secret in blob for secret in known)
            found=found or bool(re.search(rb'(?m)^-----BEGIN (?:RSA )?PRIVATE KEY-----\s*$',blob))
            # Reject plausible hardcoded service tokens, while allowing clearly labelled test fixtures.
            for candidate in re.findall(rb'(?:sk-or-v1-[A-Za-z0-9]{30,}|sk_[A-Za-z0-9_-]{24,}|hf_[A-Za-z0-9]{24,}|AIza[A-Za-z0-9_-]{30,})',blob):
                lower=candidate.lower()
                entropy=-sum((candidate.count(c)/len(candidate))*math.log2(candidate.count(c)/len(candidate)) for c in set(candidate))
                if not any(w in lower for w in (b'example',b'placeholder',b'dummy',b'fake',b'your_')) and entropy>3.3:
                    found=True
            if found:
                problems.append(str(file.relative_to(root)));break
    if problems:raise RuntimeError('Refusing public package; possible credentials in: '+', '.join(sorted(set(problems))))


def main():
    files=public_files();assert files,'No public source files selected'
    assert_no_secrets(files)
    manifest={'scope':'Public source allowlist; excludes API keys, model weights, local journals, custom voice uploads and generated recordings.','files':[{'path':str(p.relative_to(ROOT)),'bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for p in files]}
    DEST.mkdir(parents=True,exist_ok=True)
    archive=DEST/'Marico_Aarav_Source.zip'
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as output:
        for file in files:output.write(file,file.relative_to(ROOT))
        output.writestr('SOURCE_MANIFEST.json',json.dumps(manifest,indent=2)+'\n')
    (DEST/'source_manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    with zipfile.ZipFile(archive) as output:
        assert output.testzip() is None
        assert len(output.namelist())==len(files)+1
        assert not any('/.venv' in name or name=='.env' or name.startswith('outputs/') for name in output.namelist())
    result={'archive':str(archive),'files':len(files),'bytes':archive.stat().st_size,'secret_scan':'passed','published':False}
    print(json.dumps(result,indent=2))

if __name__=='__main__':main()
