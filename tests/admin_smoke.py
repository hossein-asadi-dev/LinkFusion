"""Exercise the administrator UI against the local in-memory test fixture only."""
import sys
import time
import tkinter as tk
from unittest.mock import patch

from test_admin import AdminTests
import panel


def settle():
    deadline = time.monotonic()+7
    while screen.busy:
        root.update()
        time.sleep(.02)
        assert time.monotonic() < deadline
    root.update()
    assert screen.fresh, screen.status['text']


fixture = AdminTests()
fixture.setUp()
root = tk.Tk()
root.withdraw()
try:
    screen = panel.Panel(root, fixture.app)
    settle()
    assert screen.buttons['Revoke']['state'] == 'disabled'
    screen.add.invoke()
    editor = screen.editor
    assert editor.links.get() == '8'
    assert tuple(map(int, editor.links['values'])) == tuple(range(1, 9))
    editor.links.set('3')
    editor.name.insert(0, 'alpha')
    editor.day.insert(0, '2090-10-25')
    editor.submit()
    settle()
    original = screen.selected()
    assert original['max_links'] == 3
    assert screen.tree.set('alpha', 'Max links') == '3'
    assert original['user'] == 'alpha' and screen.buttons['Export JSON']['state'] == 'normal'
    screen.buttons['Edit limits'].invoke()
    assert screen.editor.links.get() == '3'
    screen.editor.links.set('1')
    screen.editor.limit.delete(0, 'end')
    screen.editor.limit.insert(0, '30')
    screen.editor.submit()
    settle()
    assert screen.selected()['limit'] == 30_000_000
    with patch.object(panel.filedialog, 'askdirectory', return_value=str(fixture.root)), \
            patch.object(panel.messagebox, 'showinfo') as saved:
        screen.buttons['Export JSON'].invoke()
        saved.assert_called_once()
    with patch.object(panel.messagebox, 'askyesno', return_value=True):
        screen.buttons['Revoke'].invoke()
        settle()
        assert screen.selected()['status'] == 'Revoked'
        assert screen.buttons['Copy config']['state'] == 'disabled'
        screen.buttons['Regenerate'].invoke()
        settle()
        assert screen.selected()['id'] != original['id']
        assert screen.selected()['max_links'] == 1
        assert screen.selected()['limit'] == 30_000_000
    with patch.object(fixture.app, 'request', side_effect=ValueError('not reachable')):
        screen.refresh.invoke()
        while screen.busy:
            root.update()
        assert not screen.rows and screen.add['state'] == 'disabled'
    print('Local admin UI OK')
finally:
    root.destroy()
    fixture.doCleanups()
