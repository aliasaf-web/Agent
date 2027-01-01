"""Read the Debian runner's real package lists. Never install example programs."""
import json
from pathlib import Path
import sys
from threading import Event
from unittest.mock import patch

sys.path.insert(0,'/usr/share/aliasaf-agent')
import engine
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


simulate('install light video player on my pc','mpv')
simulate('find and install a lightweight text editor','featherpad')
