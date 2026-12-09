/** Local synthetic provider for accounting tests. No real API keys or paid calls. */
import { createServer } from 'node:http';

export async function startAiProvider(port: number) {
  let requests = 0;
  const server = createServer(async (request, response) => {
    response.setHeader('Content-Type', 'application/json');
    if (request.method === 'GET' && request.url === '/v1/models') {
      response.end(JSON.stringify({data:[{id:'deepseek-flash',context_length:1048576,max_output_tokens:393216}]}));
      return;
    }
    if (request.method === 'GET' && request.url === '/metrics') {
      response.end(JSON.stringify({ requests }));
      return;
    }
    if (request.method !== 'POST' || request.url !== '/v1/chat/completions') {
      response.writeHead(404).end('{}'); return;
    }
    let body = '';
    for await (const chunk of request) {
      body += String(chunk);
      if (body.length > 1024 * 1024) { response.writeHead(413).end('{}'); return; }
    }
    let payload: { model?: string; max_tokens?: number };
    try { payload = JSON.parse(body); }
    catch { response.writeHead(400).end('{}'); return; }
    if (payload.max_tokens !== 16384) { response.writeHead(400).end('{}'); return; }
    requests += 1;
    const draft = {
      description: 'Phát triển backend và API cho sản phẩm.', requirements: '- Python\n- SQL', benefits: '- Bảo hiểm',
      criteria: [
        { name: 'Python', description: 'Kinh nghiệm phát triển API', is_mandatory: true, weight: 40, min_score: 50 },
        { name: 'SQL', description: 'Truy vấn và thiết kế dữ liệu', is_mandatory: false, weight: 30, min_score: null },
        { name: 'Giao tiếp', description: 'Phối hợp trong nhóm', is_mandatory: false, weight: 30, min_score: null },
      ],
    };
    response.end(JSON.stringify({ id: 'synthetic-completion', model: payload.model,
      usage: { prompt_tokens: 2000, completion_tokens: 500, total_tokens: 2500,
        prompt_cache_hit_tokens: 1000, prompt_cache_miss_tokens: 1000 },
      choices: [{ index: 0, finish_reason: 'stop', message: { role: 'assistant', content: JSON.stringify(draft) } }],
    }));
  });
  await new Promise<void>((resolve, reject) => {
    server.once('error', reject);
    server.listen(port, '127.0.0.1', resolve);
  });
  return { url: `http://127.0.0.1:${port}/v1`, close: () => new Promise<void>((resolve, reject) => server.close(error => error ? reject(error) : resolve())) };
}
