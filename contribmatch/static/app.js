"use strict";
const el = id => document.getElementById(id);
let profile = null, running = false, chatThread = null, activeView = null, pageOffset = 0, hasMore = false;
const pageSize = 10;
const agentEnabled = document.body.dataset.agentEnabled === "true";
function node(tag, text, cls) { const n = document.createElement(tag); if(text !== undefined) n.textContent = text; if(cls) n.className = cls; return n; }
function notice(text, error=false) { el('notice').textContent=text; el('notice').className='notice'+(error?' error':''); el('notice').hidden=false; }
function githubLink(url, title) {
  const a = node('a', title);
  try { const u = new URL(url); if(u.protocol==='https:' && u.hostname==='github.com' && !u.username && !u.password) { a.href=u.href; a.target='_blank'; a.rel='noopener noreferrer'; } } catch {}
  return a;
}
async function request(path, options={}) {
  const controller = new AbortController();
  const timer = setTimeout(()=>controller.abort(), 90000);
  try {
    const response = await fetch(path, {...options, signal:controller.signal});
    let data = null;
    if(response.status !== 204) {try {data = await response.json();} catch {throw new Error('Server returned an unreadable response.');}}
    return {ok:response.ok, data, status:response.status};
  } catch(error) {
    if(error.name==='AbortError') throw new Error('Request timed out. The server may still be finishing it. Check before retrying, especially for paid agent requests.');
    throw error;
  } finally {clearTimeout(timer);}
}
function errorText(data) {
  if(Array.isArray(data?.detail)) return data.detail.map(item => item.msg).join('; ');
  return typeof data?.detail==='string' ? data.detail : 'Request failed. Check the server and local setup.';
}
function pagination() {
  el('pagination').hidden=!activeView;
  el('previous-page').disabled=running || pageOffset===0;
  el('next-page').disabled=running || !hasMore;
}
async function task(label, action) {
  if(running) return;
  const buttons = [...document.querySelectorAll('button')].map(button=>[button,button.disabled]);
  running=true; buttons.forEach(([button])=>button.disabled=true);
  el('busy').hidden=false; el('results').setAttribute('aria-busy','true'); notice(label);
  try { await action(); } catch(error) {notice(error.message, true);} finally {
    running=false; buttons.forEach(([button,disabled])=> {if(button.isConnected) button.disabled=disabled;});
    el('busy').hidden=true; el('results').setAttribute('aria-busy','false'); el('agent-submit').disabled=!agentEnabled; pagination();
  }
}
function filters() {
  const values = {};
  if(el('language').value.trim()) values.language=el('language').value.trim();
  if(el('max-age').value) values.max_age_days=el('max-age').value;
  if(el('unassigned').checked) values.unassigned_only='true';
  if(el('good-first').checked) values.good_first_issue_only='true';
  return values;
}
function clearConversation() {
  chatThread=null; el('agent-answer').hidden=true; el('agent-answer').replaceChildren();
  el('credit-consent').checked=false; el('message').value='';
  el('conversation-status').textContent='New conversation · history begins with your next successful request.';
}
function scoreBreakdown(item) {
  const details=node('details',undefined,'score-breakdown'); details.append(node('summary','Why this score?'));
  const names={cosine:'Semantic similarity',skill_overlap:'Skill / label overlap',difficulty_match:'Label-based difficulty fit',recency:'Issue recency',engagement:'Engagement / availability'};
  for(const [key,label] of Object.entries(names)) {
    const value=Number(item.score_components?.[key]), weight=Number(item.score_weights?.[key]);
    if(!Number.isFinite(value) || !Number.isFinite(weight)) continue;
    const contribution=Math.max(0,Math.min(1,value))*weight;
    const row=node('div',undefined,'factor'); row.append(node('span',`${label}: ${contribution.toFixed(4)} / ${weight.toFixed(2)}`));
    const meter=node('meter'); meter.min=0; meter.max=1; meter.value=contribution; meter.setAttribute('aria-label',`${label} weighted contribution`); row.append(meter); details.append(row);
  }
  details.append(node('p','Weighted contributions add to the heuristic score. Unknown difficulty uses a neutral value; none of these factors verifies qualification.','small'));
  return details;
}
function renderResults(items, title, personalized=false) {
  el('results-heading').textContent=title; el('result-count').textContent=`${items.length} results`; el('results').replaceChildren();
  if(!items.length) {el('results').append(node('div','No results yet. Try fewer filters, a broader query, or keyword mode. Check that issues have been ingested and embedded.','empty')); return;}
  for(const item of items) {
    const card=node('article',undefined,'card'); card.append(node('p',`${item.repo} · #${item.number}`,'meta'));
    const heading=node('h3'); heading.append(githubLink(item.html_url,item.title)); card.append(heading);
    const description=item.explanation || item.snippet; if(description) card.append(node('p',description));
    const labels=node('div',undefined,'labels'); for(const label of item.labels || []) labels.append(node('span',label,'tag')); card.append(labels);
    const badges=node('div',undefined,'labels snapshot-badges');
    if(item.language) badges.append(node('span',item.language,'tag'));
    if(item.freshness_bucket) badges.append(node('span',`${item.freshness_bucket} update · snapshot`,'tag'));
    if(Number.isInteger(item.assignee_count)) badges.append(node('span',`${item.assignee_count} assignees · snapshot`,'tag'));
    if(personalized) badges.append(node('span',`Difficulty: ${item.difficulty || 'unknown'}`,'tag'));
    card.append(badges);
    card.append(node('p',`${personalized?'Heuristic match score':'RRF score'}: ${Number(item.match_score).toFixed(4)} · not a probability`,'score'));
    if(personalized && item.score_components) card.append(scoreBreakdown(item));
    const fetched=new Date(item.indexed_at);
    if(!Number.isNaN(fetched.getTime())) card.append(node('p',`${Date.now()-fetched.getTime()>86400000?'Older snapshot · ':''}Fetched ${fetched.toLocaleString()}. Check GitHub for current status.`,'small'));
    const ask=node('button','Ask about this issue','secondary'); ask.type='button'; ask.disabled=!agentEnabled;
    ask.addEventListener('click',()=> {if(running) return; el('message').value=`Use ${profile?'explain_match':'analyze_difficulty'} for local issue_id ${item.issue_id}${profile?` and profile_id ${profile.id}`:''}. Explain the evidence for ${item.repo} GitHub issue #${item.number}, and cite its URL. Do not infer difficulty without evidence.`; el('assistant').scrollIntoView(); el('message').focus();});
    card.append(ask); el('results').append(card);
  }
}
async function loadResults(view, offset=0) {
  const params = new URLSearchParams({...view.filters,limit:String(pageSize),offset:String(offset)});
  const personalized=view.kind==='recommend';
  if(!personalized) {params.set('q',view.query); params.set('mode',view.mode);}
  const result=await request((personalized?`/api/v1/recommend/${view.profileId}`:'/api/v1/search')+'?'+params);
  if(!result.ok) throw new Error(errorText(result.data));
  const items=personalized?result.data.recommendations:result.data.results;
  activeView=view; pageOffset=offset; hasMore=result.data.has_more;
  renderResults(items,personalized?'Matches for your profile':'Search results',personalized);
  el('page-status').textContent=items.length?`Page ${Math.floor(offset/pageSize)+1} · ${offset+1}–${offset+items.length}`:'No matches';
  pagination();
  notice(personalized?'Matches use local embeddings and transparent scoring.':`Returned ${items.length} results in ${result.data.search_time_ms} ms.`);
}
el('profile-form').addEventListener('submit',event=> {event.preventDefault(); task('Building profile and finding matches…',async()=> {
  const username=el('username').value.trim(), skills=el('skills').value.trim();
  if(!username && !skills) throw new Error('Enter a GitHub username or describe your skills.');
  const body={experience_level:el('experience').value}; if(username) body.github_username=username; if(skills) body.manual_skills=skills;
  const result=await request('/api/v1/profiles',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  if(!result.ok) throw new Error(errorText(result.data));
  profile=result.data; clearConversation(); activeView=null; hasMore=false;
  renderResults([],'Finding matches for your profile');
  el('profile-summary').hidden=false; el('profile-summary').textContent=`Profile ${profile.id}: ${profile.profile_summary} ${(profile.warnings || []).join(' ')}`;
  await loadResults({kind:'recommend',profileId:profile.id,filters:filters()});
});});
for(const button of document.querySelectorAll('[data-preset]')) button.addEventListener('click',()=> {
  if(running) return;
  el('username').value=''; el('skills').value=button.dataset.preset==='python'?'Python, pytest, FastAPI, testing':'Rust, cargo, command line tools';
  el('experience').value='beginner'; el('profile-form').requestSubmit();
});
el('search-form').addEventListener('submit',event=> {event.preventDefault(); task('Searching the local index…',async()=> {
  const query=el('query').value.trim(); if(!query) throw new Error('Enter a search query.');
  await loadResults({kind:'search',query,mode:el('mode').value,filters:filters()});
});});
el('filter-form').addEventListener('submit',event=> {event.preventDefault(); task('Applying snapshot filters…',async()=> {
  if(!activeView) throw new Error('Search or create a profile before applying filters.');
  await loadResults({...activeView,filters:filters()});
});});
for(const [id,delta] of [['previous-page',-pageSize],['next-page',pageSize]]) el(id).addEventListener('click',()=>task('Loading page…',()=>loadResults(activeView,pageOffset+delta)));
el('new-conversation').addEventListener('click',()=> {if(!running) {clearConversation(); notice('New conversation started. Previous server history expires or is removed by session reset.');}});
el('reset-session').addEventListener('click',()=>task('Resetting your session…',async()=> {
  const result=await request('/api/v1/session/reset',{method:'POST'});
  if(!result.ok) throw new Error(errorText(result.data));
  profile=null; clearConversation(); activeView=null; pageOffset=0; hasMore=false;
  el('profile-summary').hidden=true; el('profile-summary').replaceChildren(); el('profile-form').reset();
  renderResults([],'Find an issue that fits'); notice('Session reset. Active profiles and chat history deleted.');
}));
el('agent-submit').disabled=!agentEnabled;
el('agent-availability').textContent=agentEnabled?'Agent enabled. Sending a question uses your configured LLM provider credits.':'Agent disabled. Restart the local server with AGENT_ENABLED=true and provider credentials to use it.';
el('agent-form').addEventListener('submit',event=> {event.preventDefault(); if(!agentEnabled) return; task('Assistant is reading tool evidence…',async()=> {
  if(!el('credit-consent').checked) throw new Error('Acknowledge provider credit usage before sending.');
  el('credit-consent').checked=false;
  const body={message:el('message').value.trim()}; if(profile) body.profile_id=profile.id; if(chatThread) body.thread_id=chatThread;
  if(!body.message) throw new Error('Enter a question.');
  const result=await request('/api/v1/agent/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  if(!result.data?.response) {
    if(result.status===404 || result.status===401) {clearConversation(); if(result.status===401) {profile=null; el('profile-summary').hidden=true;}}
    throw new Error(errorText(result.data));
  }
  if(result.data.memory_enabled && result.data.thread_id) chatThread=result.data.thread_id;
  el('conversation-status').textContent=chatThread?'Conversation active · up to six shortened messages retained.':'New conversation · memory unavailable.';
  const answer=el('agent-answer'); answer.hidden=false;
  answer.append(node('p',`You: ${body.message}`,'chat-question'),node('p',result.data.response.summary));
  for(const citation of result.data.response.citations || []) {const p=node('p');p.append(githubLink(citation.url,citation.url));answer.append(p);}
  answer.append(node('p',`Status: ${result.data.agent_status}. Tools: ${(result.data.response.tools_used || []).join(', ') || 'none'}.`,'small'));
  // Bound the visible transcript too; it is never kept in browser persistent storage.
  while(answer.childElementCount>40) answer.firstElementChild.remove();
  if(result.data.response.recommendations?.length) {activeView=null; renderResults(result.data.response.recommendations,'Local fallback recommendations',true);}
  notice(result.ok?'Assistant response ready.':`Partial response. ${(result.data.failure_codes || []).join(', ') || 'Provider unavailable'}.`,!result.ok);
});});
request('/api/v1/health').then(({ok,data})=> {el('index-status').textContent=ok?`${data.issues_count} open issues · ${data.indexed_issues_count} embeddings · ${data.index_updated_at?'Last fetched '+new Date(data.index_updated_at).toLocaleString():'No ingestion yet'}`:'Index unavailable. Check the local server.';}).catch(()=>el('index-status').textContent='Unable to check the index.');
