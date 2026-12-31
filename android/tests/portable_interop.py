"""Run from android/ with JDK on PATH and build/bc.jar downloaded."""
import os
import subprocess
import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path('../tests').resolve()))
from test_profiles import identity, profiles, config_keys

with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, LOCALAPPDATA=tmp):
    data = dict(name='example', server='192.0.2.1', keys=identity(), gaming=True)
    name = profiles.save(data)
    saved = profiles.load(name)
    password = 'example password only'
    locked = config_keys.pack(saved, password)
    split, activation = config_keys.split_config(saved)
    raw = json.dumps(saved)
    lines = [profiles.export_text(name), json.dumps(profiles.portable(saved), separators=(',', ':')),
             locked['payload'], password, raw, split['payload'], activation, raw]
    subprocess.run(['javac', '-cp', 'build/bc.jar', '-d', tmp,
                    'src/io/linkfusion/Portable.java', 'tests/PortableTest.java'], check=True)
    result = subprocess.run(['java', '-cp', tmp+os.pathsep+'build/bc.jar', 'io.linkfusion.PortableTest'],
                            input='\n'.join(lines)+'\n', text=True, stdout=subprocess.PIPE, check=True)
    profiles.delete(name)
    assert profiles.import_text(result.stdout.strip()) == name
    assert profiles.load(name) == saved
    print('Portable link round trip, encrypted imports and rejection checks passed')
