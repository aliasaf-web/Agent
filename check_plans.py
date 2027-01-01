"""Read the Debian runner's real package lists. Never install example programs."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import Mock,patch

sys.path.insert(0,'/usr/share/aliasaf-agent')
import actions
import engine
import facts
import packages
import permissions


def simulate(question,package):
    stop = Event()
    policy = permissions.Policy('balanced',Path.cwd(),{'shell':True})
    def context(task):
        assert task['action'] in ('system_info','package_search')
        assert policy.automatic(task,False,Path.cwd())
        return permissions.AUTO
    def model(messages):
        prompt = messages[-1]['content']
        assert 'Debian' in prompt and package+' - ' in prompt, 'Missing system or repository match'
        return json.dumps(dict(action='propose_install',package=package,reason='Matches the requested purpose.'))
    def read_only(args,**options):
        assert args[0] in (packages.DPKG, packages.CACHE) or (
            args[0]==packages.APT and '--simulate' in args)
        return run(args,**options)
    run = packages.command
    with patch.object(packages,'command',side_effect=read_only):
        choice=engine.run(model,[dict(role='user',content=question)],Path.cwd(),context,
                          lambda *_:None,stop)
        assert isinstance(choice,packages.Proposal) and choice.package==package,choice
        assert isinstance(choice.plan,packages.Plan),choice
        assert choice.description
        assert packages.install(choice,lambda _:False,stop)=='Installation cancelled.'
        print('Validated and declined',package,choice.plan.version)


def check_empty_version():
    """Exercise the real dpkg-query output for a known but absent package."""
    run = packages.command
    def read_only(args,**options):
        if args[0]==packages.DPKG:
            return run([args[0],'--admindir='+folder,*args[1:]],**options)
        assert args[0]==packages.APT and '--simulate' in args
        return run(args,**options)

    with TemporaryDirectory() as folder, patch.object(packages,'command',side_effect=read_only):
        (Path(folder)/'status').write_text(
            'Package: mpv\nStatus: unknown ok not-installed\nArchitecture: amd64\n\n')
        for prompt in ('install mpv','install mpv in my pc'):
            task = actions.direct(prompt,connected=True)
            assert task==dict(action='install',package='mpv')
            approve = Mock(return_value=False)
            assert packages.install(task['package'],approve,Event())=='Installation cancelled.'
            approve.assert_called_once()
            assert approve.call_args.args[0]['preview'].startswith('mpv ')
            print('Reached review with an empty version for',prompt)


def check_facts():
    """The runner is probed, never assumed."""
    probed = facts.probe()
    assert 'apt' in probed['managers'], probed
    summary = facts.summary(probed)
    assert 'package manager: apt' in summary, summary
    assert 'Package managers: apt' in facts.describe(probed), summary
    assert facts.parse_release('ID=fedora\nID_LIKE=rhel\n')['family']=='fedora'
    assert facts.parse_release('ID=someos\n')['family']==''
    print('Probed', summary)


check_facts()
check_empty_version()
simulate('install light video player on my pc','mpv')
simulate('find and install a lightweight text editor','featherpad')
