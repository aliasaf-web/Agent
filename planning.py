"""Track effects and observations for one turn without interpreting user language."""
import hashlib
import json
import permissions


def signature(task):
    data = json.dumps(task,sort_keys=True,ensure_ascii=False,separators=(',',':'))
    return hashlib.sha256(data.encode()).hexdigest()


def mutation(task):
    return permissions.risk_of(task)=='write' or task['action'] in ('trash','service_action') or (
        task['action']=='shell' and permissions.risk_of(task)=='privileged')


class Evidence:
    """Read checks are repeatable. Each write has its own receipt and verification state."""
    def __init__(self):
        self.completed = set()
        self.failures = {}
        self.commands = {}
        self.checked = set()
        self.shell_reads = False
        self.researched = False
        self.last = None
        self.stalled = False

    def observe(self,step,task,output,ok):
        action = task['action']
        key = signature(task)
        changed = mutation(task)
        state = 'observed' if ok else 'failed'
        if action in ('search','page'):
            self.researched = True
        if changed:
            if ok:
                self.completed.add(key)
                self.failures.pop(key,None)
                state = 'verified' if action!='shell' else 'command exited successfully, effect unverified'
                if action=='shell':
                    self.commands[str(step)] = key
            else:
                self.failures[key] = (step,action,output)
        elif action=='shell':
            self.shell_reads = True
            if ok:
                state = 'inspection only, no change performed'
            check = str(task.get('checks',''))
            if ok and check in self.commands:
                self.checked.add(check)
                state = 'check passed for command '+check
        # A changed result or a different operation is progress. A verification
        # after a write may legitimately use the same command as a prior probe.
        event = (key,signature(output))
        self.stalled = self.last==event
        self.last = event
        return dict(step=step,action=action,success=ok,state=state,output=output)

    def report(self,answer):
        notes = []
        for step,action,error in self.failures.values():
            notes.append(f'Step {step} · {action} failed. '+error.removeprefix('Action failed: '))
        pending = [step for step in self.commands if step not in self.checked]
        if pending:
            notes.append('Command effects unverified · step '+', '.join(pending)+'.')
        elif self.shell_reads and not self.completed and not self.failures:
            notes.append('Only inspection commands ran. No change was verified.')
        return '\n\n'.join([*notes,answer])
