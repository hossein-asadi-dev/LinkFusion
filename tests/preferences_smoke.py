"""Exercise preferences across two fresh Tk processes without touching real profiles."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def exercise():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'client'))
    import relay_profiles as profiles
    from test_profiles import identity, certificate
    from link_report import STABILITY, LOAD
    first = sys.argv[1] == 'first'
    if first:
        profiles.save(dict(name='office',server='192.0.2.1',keys=identity() | certificate()))
        profiles.save(dict(name='other',server='192.0.2.1',keys=identity()))
    path = Path(sys.path[0]) / 'LinkFusion.pyw'
    app = dict(__file__=str(path))
    exec(path.read_text(encoding='utf-8-sig').split('root.after(100,lambda:scan')[0],app)
    root = app['root']
    root.withdraw()
    tree = app['tree']
    errors = []
    root.report_callback_exception = lambda *args: errors.append(args)
    app['apply_scan'](False, {'10.0.0.1':'Wifi','10.0.0.2':'Mobile'} if first else {'10.0.0.9':'Wifi'})
    choices = dict(mode='MPTCP',protect=True,auto_select=False,adaptive=False,whole=True,
                   full_tunnel=True,kill_switch=True,relay_session=True)
    if first:
        app['select_profile']('office','Test')
        for key,value in choices.items():
            app[key].set(value)
        tree.selection_set(['10.0.0.2'])
        root.update()
        app['relay'].set('Other')
        assert app['mode'].get()=='UDP' and not app['whole'].get()
        app['select_profile']('office','Test')
    else:
        assert app['relay'].get()=='Office' and not tree.selection()
        app['apply_scan'](False, {'10.0.0.9':'Wifi','10.1.1.3':'Mobile','10.1.1.4':'New'})
        assert tree.selection()==('10.1.1.3',)
    for key,value in choices.items():
        assert app[key].get()==value, key
    report = app['LinkReport'](root,None,None,None,app['prefs'])
    report.withdraw()
    report.prepare(['Wifi','Mobile'],'Test',True)
    if first:
        report.duration.set(STABILITY)
        report.duration.event_generate('<<ComboboxSelected>>')
        report.target.set(LOAD)
        report.target.event_generate('<<ComboboxSelected>>')
        report.minutes.set('23')
        report.budget.set('234')
    else:
        assert report.duration.get()==STABILITY and report.target.get()==LOAD
        assert report.minutes.get()=='23' and report.budget.get()=='234'
    root.update()
    assert app['proc'] is None and not errors, errors
    root.destroy()


if __name__=='__main__':
    if len(sys.argv)==1:
        with tempfile.TemporaryDirectory() as directory:
            for phase in ['first','second']:
                subprocess.run([sys.executable,__file__,phase],check=True,
                    env=dict(os.environ,LOCALAPPDATA=directory,LINKFUSION_RELAY=''))
        print('Preferences restart OK')
    else:
        exercise()
