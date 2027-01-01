"""Live release check against our own public install page. No model or downloads."""
from pathlib import Path
import re
import sys
import threading
from unittest.mock import Mock,patch

sys.path.insert(0,'/usr/share/aliasaf-agent')
import engine
import permissions

url = 'https://github.com/aliasaf-web/agent'
question = 'tell me how to install '+url
receipts = []
model = Mock(return_value='Use the package from the install guide.')
policy = permissions.Policy('balanced',Path.cwd(),{'shell':False})
with patch.object(engine,'search') as search:
    answer = engine.run(model,[dict(role='user',content=question)],Path.cwd(),
        lambda task:permissions.AUTO if policy.automatic(task,False,Path.cwd()) else False,
        lambda *_:None,threading.Event(),receipts=receipts)
    search.assert_not_called()
assert [task for task,_ in receipts]==[dict(action='page',url=url)],answer
model.assert_called_once()
text = model.call_args.args[0][-1]['content']
package = re.search(r'sudo apt install \./(aliasaf-agent_[\d.]+_all\.deb)',text)
assert package, 'Missing installation command in page text'
assert url+'/raw/refs/heads/main/packages/'+package[1] in text, 'Missing download link'
assert ']('+url+')' in answer
print('Live repository check passed. Found the install command and link for',package[1])
