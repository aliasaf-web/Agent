"""Plan one turn from the user's request. Provider replies can never grant capabilities."""
import re

import research

_PREFIX = re.compile(r"^(?:(?:please|can you|could you|would you|will you|i (?:want|need) you to) )+")
_ADVICE = re.compile(r"^(?:(?:show|teach|tell|give) me )?(?:how\b|why\b|explain\b|what (?:would|is)\b|"
                     r"instructions\b|steps\b|should i\b)")
_NEGATIVE = re.compile(r"\b(?:do not|don't|never|without|avoid|no need to)\s+(?:\w+\s+){0,2}"
                       r"(?:run|execut|install|chang|creat|modif|writ|set up)")
_INSTALL = re.compile(r"^(?:install\b|(?:find|choose|pick|recommend|select)\b.*?\b(?:and|then)\s+"
                      r"(?:please )?install\b|get\b.+\binstalled\b)")
_OTHER_TARGET = re.compile(r"\b(?:on|for|to|in) (?:my |the |a |an |this )?(?:remote|another|someone else's|"
                           r"server|virtual machine|container|windows|macos|android|ios|iphone|ipad|phone)\b")
_LOCAL = re.compile(r"\b(?:on|for|with|about|from|to|in) (?:my|this|the local) "
                    r"(?:pc|computer|desktop|machine|system|laptop|device)\b")
_ADVICE_ONLY = re.compile(r"^(?:recommend|suggest|which|what(?:'s| is) (?:a|the) (?:good|best))\b")


def normalise(prompt):
    text = ' '.join(prompt.casefold().replace('’',"'").split())
    return _PREFIX.sub('',text).strip(' ?!.')


def intent(prompt):
    text = normalise(prompt)
    if _ADVICE.match(text) or _NEGATIVE.search(text):
        return 'explain'
    if (_INSTALL.match(text) and not _OTHER_TARGET.search(text)
            and not re.search(r'[/\\;\x60|<>\n]|\.deb\b|\b(?:only explain|instructions only|if|unless)\b',
                              prompt,re.I)):
        return 'install'
    if _ADVICE_ONLY.match(text) and not re.search(r'\b(?:and|then) (?:save|write|create|edit|run)\b',text):
        return 'recommend'
    # Only enforce an operation for clear, explicit action requests. Ordinary
    # language stays with the model, including text about technical subjects.
    if re.match(r'^(?:edit|update|revise) (?:the |my |this )?(?:file\b|[\w/.-]+\.\w+\b)',text):
        return 'edit'
    create = re.match(r'^(?:create|make|write|save) (?:a |the |my )?(?:new )?'
                      r'(file\b|folder\b|directory\b|[\w/.-]+\.[a-z]\w*\b)',text)
    if create:
        return 'mkdir' if create[1] in ('folder','directory') else 'create'
    if re.match(r'^(?:run|execute) (?:(?:the )?command\b|\S+$)',text):
        return 'command'
    if re.match(r'^(?:find|list|read|search|show)\b.*\b(?:files?|folder|directory|workspace)\b',text):
        return 'lookup'
    return 'chat'


def needs_system(request,goal):
    """Supply minimal device context only for tasks about the current environment."""
    text = normalise(request)
    if research.URL.search(request) or _OTHER_TARGET.search(text):
        return False
    if goal=='install' or _LOCAL.search(text):
        return True
    if goal in ('explain','recommend'):
        return bool(re.search(r'\b(?:install|software|application|app|program|utility|package)\b',text))
    return False


def tools(names,request,install_enabled):
    goal = intent(request)
    allowed = list(names)
    if goal=='install':
        # Choosing software needs information and a reviewed proposal, never a shell.
        allowed = [t for t in allowed if t in ('system_info','package_status','package_search',
                                               'propose_install','search','page')]
    if goal!='install' or not install_enabled:
        allowed = [t for t in allowed if t!='propose_install']
    if goal in ('explain','recommend'):
        allowed = [t for t in allowed if t not in ('shell','edit','mkdir','create')]
    return allowed
