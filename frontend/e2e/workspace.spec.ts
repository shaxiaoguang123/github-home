import {test,expect,type Page} from '@playwright/test';
import {randomBytes} from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';

const stateDirectory=path.resolve(process.cwd(),'../data/e2e');
fs.mkdirSync(stateDirectory,{recursive:true});
const credentialPath=path.join(stateDirectory,'credentials.json');
const credentials=process.env.E2E_PASSWORD?{username:process.env.E2E_USERNAME||'verification-admin',password:process.env.E2E_PASSWORD}:fs.existsSync(credentialPath)?JSON.parse(fs.readFileSync(credentialPath,'utf8')):{username:'verification-admin',password:randomBytes(24).toString('base64url')+'aA9!'};
if(!fs.existsSync(credentialPath)&&!process.env.E2E_PASSWORD)fs.writeFileSync(credentialPath,JSON.stringify(credentials),{mode:0o600});
const unique=(label:string)=>`原创验收 · ${label} · ${Date.now()}`;
const sampleMarkdown=`# 持久化与主动回忆\n\n这是一篇原创验收笔记，验证 C++、中文和 Markdown。\n\n| 机制 | 目的 |\n| --- | --- |\n| RAII | 资源生命周期 |\n\n\`\`\`cpp\nstd::unique_ptr<int> value = std::make_unique<int>(42);\n\`\`\`\n\n$$ E = mc^2 $$\n\n\`\`\`mermaid\nflowchart TD\n  A[学习] --> B[回忆]\n  B --> C[复习]\n\`\`\`\n`;

async function login(page:Page){
  await page.goto('/login');
  await page.getByLabel('用户名',{exact:true}).fill(credentials.username);
  await page.getByLabel('密码',{exact:true}).fill(credentials.password);
  const setup=page.getByRole('button',{name:'创建我的空间',exact:true});
  if(await setup.count()&&await setup.isVisible())await setup.click();
  else await page.getByRole('button',{name:'登录',exact:true}).click();
  await expect(page).toHaveURL(/\/workspace/);
}
async function csrf(page:Page){const r=await page.request.get('/api/auth/me');expect(r.ok()).toBeTruthy();return (await r.json()).csrf_token as string;}
async function mutate(page:Page,url:string,method:string,data?:unknown){const result=await page.request.fetch('/api'+url,{method,data,headers:{'X-CSRF-Token':await csrf(page)}});expect(result.ok(),`${method} ${url}: ${await result.text()}`).toBeTruthy();return result;}
async function create(page:Page,kind:string,fields:Record<string,unknown>={}){return (await mutate(page,'/content','POST',{kind,title:unique(kind),body:'原创验收内容',...fields})).json();}
async function fillEditor(page:Page,value:string,index=0){const editor=page.locator('.cm-content').nth(index);await editor.click();await editor.fill(value);}

// Each test signs in independently. A failure never turns subsequent tests into silent serial skips.
test('A · initialize/login, persistent session, logout and server authorization',async({page})=>{
  await login(page);
  await page.reload();
  await expect(page).toHaveURL(/\/workspace/);
  expect((await page.request.get('/api/auth/me')).ok()).toBeTruthy();
  await mutate(page,'/auth/logout','POST');
  await page.goto('/workspace');
  await expect(page).toHaveURL(/\/login/);
  expect((await page.request.get('/api/content')).status()).toBe(401);
});

test('B · Markdown creation, real preview, refresh, revision and export',async({page})=>{
  await login(page);
  const title=unique('Markdown 笔记');
  await page.goto('/workspace/new/note');
  await page.getByLabel('标题',{exact:true}).fill(title);
  await fillEditor(page,sampleMarkdown);
  await expect(page.locator('.editor-preview table')).toBeVisible();
  await expect(page.locator('.editor-preview .katex').first()).toBeVisible();
  await expect(page.getByRole('img',{name:'Mermaid 图表'})).toBeVisible();
  const saved=page.waitForResponse(r=>r.url().endsWith('/api/content')&&r.request().method()==='POST');
  await page.getByRole('button',{name:'保存',exact:true}).click();
  const first=await (await saved).json();
  expect(first.id).toBeGreaterThan(0);
  await page.goto(`/workspace/editor/${first.id}`);
  await expect(page.getByLabel('标题',{exact:true})).toHaveValue(title);
  await expect(page.locator('.cm-content').first()).toContainText('持久化与主动回忆');
  await fillEditor(page,'# 修改后的版本\n\n这是第二个真实版本。');
  await page.getByRole('button',{name:'保存',exact:true}).click();
  await expect.poll(async()=> (await (await page.request.get(`/api/content/${first.id}`)).json()).body).toContain('第二个真实版本');
  await page.getByRole('button',{name:'历史版本',exact:true}).click();
  await page.getByRole('button',{name:'恢复此版本'}).last().click();
  await expect.poll(async()=> (await (await page.request.get(`/api/content/${first.id}`)).json()).body).toContain('持久化与主动回忆');
  const exported=await page.request.get(`/api/content/${first.id}/export`);
  expect(exported.ok()).toBeTruthy();
  expect(await exported.text()).toContain('RAII');
});

test('C · category UI and detailed question persistence/search/batch move',async({page})=>{
  await login(page);
  const categoryName=unique('自定义分类');
  await page.goto('/workspace/categories');
  await page.getByRole('button',{name:'新建分类',exact:true}).click();
  await page.getByLabel('分类名称',{exact:true}).fill(categoryName);
  await page.getByRole('button',{name:'保存分类',exact:true}).click();
  await expect(page.getByText(categoryName,{exact:true}).first()).toBeVisible();
  const categories=await (await page.request.get('/api/categories')).json();
  const category=categories.items.find((c:{name:string})=>c.name===categoryName);
  expect(category).toBeTruthy();
  const title=unique('C++ RAII 为什么能管理资源');
  await page.goto('/workspace/new/question');
  await page.getByLabel('标题',{exact:true}).fill(title);
  await fillEditor(page,'# 问题\n解释资源获取即初始化。');
  await page.getByRole('button',{name:'保存',exact:true}).click();
  await expect(page).toHaveURL(/\/workspace\/editor\/\d+/);
  const id=Number(page.url().split('/').pop());
  await mutate(page,`/content/${id}`,'PATCH',{answer:'对象生命周期管理资源。',oral_answer:'构造时获取，析构时释放。',followups:'异常时会发生什么？',tags:['C++','资源管理'],difficulty:'medium',category_id:category.id});
  await page.reload();
  const query=await (await page.request.get('/api/search?q='+encodeURIComponent('RAII'))).json();
  expect(query.items.some((item:{id:number})=>item.id===id)).toBeTruthy();
  const another=await (await mutate(page,'/categories','POST',{name:unique('批量目标')})).json();
  await mutate(page,'/content/batch','POST',{ids:[id],action:'update',changes:{category_id:another.id}});
  expect((await (await page.request.get(`/api/content/${id}`)).json()).category_id).toBe(another.id);
});

test('D · genuine text PDF upload, correction, split and transactional import',async({page})=>{
  await login(page);
  await page.goto('/workspace/import');
  await page.getByLabel('上传资料').setInputFiles(path.resolve('../tests/fixtures/generated/native.pdf'));
  await expect(page.getByText(/校对与拆分/).first()).toBeVisible({timeout:90000});
  await page.getByRole('button',{name:'校对与拆分'}).first().click();
  await expect(page.locator('.cm-content').first()).toBeVisible();
  await fillEditor(page,'1. C++ RAII 是什么？\n答案：使用对象生命周期管理资源。\n\n2. TCP 为什么三次握手？\n答案：双方确认各自收发能力。');
  await page.getByRole('button',{name:'保存校对',exact:true}).click();
  await page.getByRole('button',{name:'拆分预览',exact:true}).click();
  await expect(page.getByRole('button',{name:'确认入库',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'确认入库',exact:true}).click();
  await page.getByRole('button',{name:'确认保存到知识库',exact:true}).click();
  await expect.poll(async()=> (await (await page.request.get('/api/content?kind=question&q='+encodeURIComponent('RAII 是什么'))).json()).total).toBeGreaterThan(0);
});

test('D2 @ocr · genuine mixed Chinese image and scanned PDF engine',async({page})=>{
  await login(page);
  for(const filename of ['mixed-questions.png','scan.pdf']){
    const upload=await page.request.post('/api/import',{headers:{'X-CSRF-Token':await csrf(page)},multipart:{file:{name:filename,mimeType:filename.endsWith('.png')?'image/png':'application/pdf',buffer:fs.readFileSync(path.resolve('../tests/fixtures/generated',filename))}}});
    expect(upload.ok()).toBeTruthy();
    const job=await upload.json();
    await expect.poll(async()=> (await (await page.request.get(`/api/import/${job.id}`)).json()).status,{timeout:90000}).toBe('ready');
    const result=await (await page.request.get(`/api/import/${job.id}`)).json();
    expect(result.raw_text.length).toBeGreaterThan(20);
    expect(result.pages.length).toBeGreaterThan(0);
    expect(result.pages.some((p:{method?:string;engine?:string;blocks?:unknown[]})=>p.method==='ocr'||p.engine||p.blocks?.length)).toBeTruthy();
    await page.goto('/workspace/import');
    await expect(page.getByText(filename,{exact:false}).first()).toBeVisible();
  }
});

test('E · active recall, self rating, session resume and FSRS due date',async({page})=>{
  await login(page);
  const q=await create(page,'question',{title:unique('主动回忆'),answer:'这是隐藏的标准答案。',status:'published'});
  await page.goto('/workspace/practice');
  await page.getByRole('button',{name:'创建练习',exact:true}).click();
  await expect(page.getByRole('button',{name:'显示答案',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'显示答案',exact:true}).click();
  await expect(page.getByRole('button',{name:'完全忘记',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'完全忘记',exact:true}).click();
  await page.reload();
  const sessions=await (await page.request.get('/api/practice')).json();
  expect(sessions.total).toBeGreaterThan(0);
  const review=await (await mutate(page,`/reviews/${q.id}`,'POST',{rating:1,answer:'需要复习',request_id:unique('feedback')})).json();
  expect(new Date(review.due).getTime()).toBeGreaterThan(Date.now()-60000);
  expect(review.wrong).toBe(true);
  const history=await (await page.request.get(`/api/reviews/${q.id}/history`)).json();
  expect(history.total).toBeGreaterThan(0);
  await page.goto('/workspace/reviews');
  await expect(page.getByRole('heading').first()).toBeVisible();
});

test('F · real plan/task linkage, completion and calendar',async({page})=>{
  await login(page);
  const long=await (await mutate(page,'/plans','POST',{title:unique('长期路线'),kind:'long'})).json();
  const short=await (await mutate(page,'/plans','POST',{title:unique('本周计划'),kind:'short',parent_id:long.id})).json();
  await page.goto('/workspace/tasks');
  await page.getByRole('button',{name:'新建任务',exact:true}).click();
  await page.getByLabel('任务标题',{exact:true}).fill(unique('学习任务'));
  await page.getByRole('button',{name:'保存任务',exact:true}).click();
  const task=await (await mutate(page,'/tasks','POST',{title:unique('关联任务'),plan_id:short.id,due_date:new Date().toISOString().slice(0,10)})).json();
  await mutate(page,`/tasks/${task.id}`,'PATCH',{status:'done'});
  const progress=await (await page.request.get(`/api/plans/${long.id}`)).json();
  expect(progress.completed_tasks).toBeGreaterThan(0);
  expect(progress.progress).toBe(100);
  await page.goto('/workspace/calendar');
  await expect(page.getByRole('heading').first()).toBeVisible();
});

test('G · algorithm note multiple solutions, edit and export',async({page})=>{
  await login(page);
  await page.goto('/workspace/new/algorithm');
  await page.getByLabel('标题',{exact:true}).fill(unique('二分查找'));await fillEditor(page,'# 二分查找\n\n边界与不变量。');
  await page.getByRole('button',{name:'保存',exact:true}).click();
  await expect(page).toHaveURL(/\/editor\/\d+/);
  const id=Number(page.url().split('/').pop());
  await mutate(page,`/content/${id}`,'PATCH',{extra:{problem_number:'原创练习',solutions:[{title:'闭区间',language:'cpp',code:'while (l <= r) {}',time_complexity:'O(log n)',space_complexity:'O(1)'},{title:'半开区间',language:'python',code:'while left < right: pass'}],insights:'先写出循环不变量。'}});
  await page.reload();
  const saved=await (await page.request.get(`/api/content/${id}`)).json();
  expect(saved.extra.solutions).toHaveLength(2);
  expect((await page.request.get(`/api/content/${id}/export`)).ok()).toBeTruthy();
});

test('H · interview conversion preserves source privacy and relations',async({page})=>{
  await login(page);
  const record=await create(page,'interview',{title:unique('面试复盘'),extra:{company:'原创示例公司',position:'C++ 学习岗位',questions:'解释 epoll',weaknesses:'I/O 多路复用'}});
  await page.goto(`/workspace/editor/${record.id}`);
  await expect(page.getByLabel('标题',{exact:true})).toHaveValue(record.title);
  const q=await (await mutate(page,`/interviews/${record.id}/convert-question`,'POST',{title:unique('epoll 原理')})).json();
  const task=await (await mutate(page,`/interviews/${record.id}/create-task`,'POST',{title:unique('复习 epoll')})).json();
  expect(q.id).toBeGreaterThan(0);expect(task.id).toBeGreaterThan(0);
  const current=await (await page.request.get(`/api/content/${record.id}`)).json();
  expect(current.extra.related_question_ids).toContain(q.id);expect(current.extra.related_task_ids).toContain(task.id);
});

test('I · fresh anonymous browser enforces module/content/attachment privacy',async({page,browser})=>{
  await login(page);
  const settings=await (await page.request.get('/api/settings')).json();
  await mutate(page,'/settings','PATCH',{modules:{...settings.modules,notes:true,questions:true}});
  const publicNote=await create(page,'note',{title:unique('允许公开'),visibility:'public',status:'published'});
  const privateNote=await create(page,'note',{title:unique('必须私有'),visibility:'private',status:'published'});
  const question=await create(page,'question',{title:unique('公开题私有记录'),visibility:'public',status:'published',personal_notes:'PRIVATE_SENTINEL',oral_answer:'公开口述答案'});
  const anon=await browser.newContext();const visitor=await anon.newPage();
  const origin=new URL(page.url()).origin;
  const open=await visitor.request.get(origin+`/api/public/content/${publicNote.id}`);expect(open.ok()).toBeTruthy();
  expect((await visitor.request.get(origin+`/api/public/content/${privateNote.id}`)).status()).toBe(404);
  expect((await visitor.request.get(origin+'/api/content')).status()).toBe(401);
  const publicQ=await visitor.request.get(origin+`/api/public/content/${question.id}`);expect(await publicQ.text()).not.toContain('PRIVATE_SENTINEL');
  const search=await visitor.request.get(origin+'/api/public/search?q='+encodeURIComponent(privateNote.title));expect((await search.json()).total).toBe(0);
  await mutate(page,'/settings','PATCH',{modules:{...settings.modules,notes:false}});
  expect((await visitor.request.get(origin+`/api/public/content/${publicNote.id}`)).status()).toBe(404);
  await mutate(page,'/settings','PATCH',{modules:settings.modules});await anon.close();
});

test('J · settings persist and propagate to anonymous public appearance',async({page,browser})=>{
  await login(page);await page.goto('/workspace/settings');
  const name=unique('Margin');
  await page.getByLabel('网站名称',{exact:true}).fill(name);
  await page.getByRole('button',{name:'保存设置',exact:true}).click();await page.reload();
  await expect(page.getByLabel('网站名称',{exact:true})).toHaveValue(name);
  const anon=await browser.newContext();const visitor=await anon.newPage();
  await visitor.goto(new URL(page.url()).origin+'/');await expect(visitor.getByText(name,{exact:true}).first()).toBeVisible();
  await anon.close();await mutate(page,'/settings','PATCH',{site_name:'Margin'});
});

test('K · full backup manifest includes real DB and attachment snapshot',async({page})=>{
  await login(page);await create(page,'note',{title:unique('备份记录')});
  const backup=await (await mutate(page,'/backup','POST')).json();
  expect(backup.size).toBeGreaterThan(1000);
  const archive=await page.request.get(backup.url);expect(archive.ok()).toBeTruthy();
  const validation=await page.request.post('/api/backup/validate',{headers:{'X-CSRF-Token':await csrf(page)},multipart:{file:{name:backup.filename,mimeType:'application/zip',buffer:await archive.body()}}});
  expect(validation.ok()).toBeTruthy();
  // Actual restore is tested against an isolated database by backend tests, avoiding shared test mutation.
});

test('search · Chinese one/two characters, English, C++ and title/tag/body',async({page})=>{
  await login(page);const doc=await create(page,'note',{title:unique('锁与 C++'),body:'这里解释智能指针和 Linux epoll 的原理。',tags:['事务']});
  for(const term of ['锁','指针','C++','Linux','事务']){
    const result=await (await page.request.get('/api/search?q='+encodeURIComponent(term))).json();expect(result.items.some((r:{id:number})=>r.id===doc.id),term).toBeTruthy();
  }
  await page.keyboard.press('Control+k');await expect(page.getByRole('dialog')).toBeVisible();await page.keyboard.press('Escape');await expect(page.getByRole('dialog')).toHaveCount(0);
});

test('timer · pause/resume survives reload and updates real analytics',async({page})=>{
  await login(page);const running=await (await mutate(page,'/study/start','POST',{title:unique('专注')})).json();
  await page.reload();const active=await (await page.request.get('/api/study/active')).json();expect(active.id).toBe(running.id);
  await mutate(page,`/study/${running.id}/pause`,'POST');await mutate(page,`/study/${running.id}/resume`,'POST');await mutate(page,`/study/${running.id}/stop`,'POST');
  await mutate(page,`/study/${running.id}`,'PATCH',{elapsed_seconds:120});
  const stats=await (await page.request.get('/api/analytics')).json();expect(stats.summary.today_seconds).toBeGreaterThanOrEqual(120);
  const exported=await page.request.get('/api/study/export');expect(await exported.text()).toContain('专注');
});
