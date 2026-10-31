import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        messages = body['messages']
        last = max(i for i, m in enumerate(messages) if m['role'] == 'user')
        recent = messages[last:]
        tools = [m for m in recent if m['role'] == 'tool']
        chunks = []
        if '[stub:propose]' in recent[0]['content'] and len(tools) < 2:
            if not tools:
                name, args = 'finance_search_transactions', {'limit': 2 if '[second]' in recent[0]['content'] else 1}
            else:
                result = json.loads(tools[-1]['content'])
                tx = result['transactions'][1 if '[second]' in recent[0]['content'] else 0]
                name = 'finance_propose_recategorize'
                args = {'transaction_ids': [tx['transaction_id']], 'category': 'GENERAL_SERVICES' if tx['category_code'] == 'ENTERTAINMENT' else 'ENTERTAINMENT'}
            chunks = [{'tool_calls': [{'index': 0, 'id': 'call_' + str(len(tools)), 'function': {'name': name, 'arguments': json.dumps(args)}}]}]
        else:
            text = 'I proposed a change — tap Apply to confirm.' if tools else 'Stub answer.'
            chunks = [{'content': text[:len(text)//2]}, {'content': text[len(text)//2:]}]
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.end_headers()
        for chunk in chunks:
            self.wfile.write(('data: ' + json.dumps({'choices': [{'delta': chunk}]}) + '\n\n').encode())
        self.wfile.write(b'data: [DONE]\n\n')

ThreadingHTTPServer(('0.0.0.0', 8000), Handler).serve_forever()
