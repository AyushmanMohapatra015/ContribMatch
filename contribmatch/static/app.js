"use strict";
const el = id => document.getElementById(id);
let profile = null, running = false;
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
  let data; try {data = await response.json();} catch {throw new Error('Server returned an unreadable response.');}
  return {ok:response.ok, data, status:response.status};
  } catch(error) {
    if(error.name==='AbortError') throw new Error('Request timed out. The server may still be finishing it. Check before retrying, especially for paid agent requests.');
    throw error;
  } finally {clearTimeout(timer);}
}
function errorText(data) {
  if(Array.isArray(data.detail)) return data.detail.map(item => item.msg).join('; ');
  return typeof data.detail==='string' ? data.detail : 'Request failed. Check the server and local setup.';
}
async function task(label, action) {
  if(running) return;
  running=true; document.querySelectorAll('button[type=submit]').forEach(b=>b.disabled=true); notice(label);
  try { await action(); } catch(error) {notice(error.message, true);} finally {
    running=false; document.querySelectorAll('button[type=submit]').forEach(b=>b.disabled=false); el('agent-submit').disabled=!agentEnabled;
  }
}
function renderResults(items, title, personalized=false) {
  el('results-heading').textContent=title; el('result-count').textContent=`${items.length} results`; el('results').replaceChildren();
  if(!items.length) {el('results').append(node('div','No results yet. Try a broader query, keyword mode, or check that issues have been ingested and embedded.','empty')); return;}
  for(const item of items) {
    const card=node('article',undefined,'card'); card.append(node('p',`${item.repo} · #${item.number}`,'meta'));
    const heading=node('h3'); heading.append(githubLink(item.html_url,item.title)); card.append(heading);
    const description=item.explanation || item.snippet; if(description) card.append(node('p',description));
    const labels=node('div',undefined,'labels'); for(const label of item.labels || []) labels.append(node('span',label,'tag')); card.append(labels);
    card.append(node('p',`${personalized?'Heuristic match score':'RRF score'}: ${Number(item.match_score).toFixed(4)} · not a probability`,'score'));
    const fetched=new Date(item.indexed_at);
    if(!Number.isNaN(fetched.getTime())) card.append(node('p',`${Date.now()-fetched.getTime()>86400000?'Older snapshot · ':''}Fetched ${fetched.toLocaleString()}. Check GitHub for current status.`,'small'));
    const ask=node('button','Ask about this issue','secondary'); ask.type='button'; ask.disabled=!agentEnabled;
    ask.addEventListener('click',()=> {el('message').value=`Use ${profile?'explain_match':'analyze_difficulty'} for local issue_id ${item.issue_id}${profile?` and profile_id ${profile.id}`:''}. Explain the evidence for ${item.repo} GitHub issue #${item.number}, and cite its URL. Do not infer difficulty without evidence.`; el('assistant').scrollIntoView(); el('message').focus();});
    card.append(ask); el('results').append(card);
  }
}
el('profile-form').addEventListener('submit',event=> {event.preventDefault(); task('Building profile and finding matches…',async()=> {
  const username=el('username').value.trim(), skills=el('skills').value.trim();
  if(!username && !skills) throw new Error('Enter a GitHub username or describe your skills.');
  const body={experience_level:el('experience').value}; if(username) body.github_username=username; if(skills) body.manual_skills=skills;
  const result=await request('/api/v1/profiles',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  if(!result.ok) throw new Error(errorText(result.data));
  profile=result.data; el('profile-summary').hidden=false; el('profile-summary').textContent=`Profile ${profile.id}: ${profile.profile_summary} ${(profile.warnings || []).join(' ')}`;
  const matches=await request(`/api/v1/recommend/${profile.id}?limit=10`); if(!matches.ok) throw new Error(errorText(matches.data));
  renderResults(matches.data.recommendations,'Matches for your profile',true); notice('Profile saved. Recommendations use local embeddings and transparent scoring.');
});});
el('search-form').addEventListener('submit',event=> {event.preventDefault(); task('Searching the local index…',async()=> {
  const query=el('query').value.trim(); if(!query) throw new Error('Enter a search query.');
  const result=await request('/api/v1/search?'+new URLSearchParams({q:query,mode:el('mode').value,limit:'10'}));
  if(!result.ok) throw new Error(errorText(result.data)); renderResults(result.data.results,'Search results'); notice(`Returned ${result.data.total_results} results in ${result.data.search_time_ms} ms.`);
});});
el('agent-submit').disabled=!agentEnabled;
el('agent-availability').textContent=agentEnabled?'Agent enabled. Sending a question uses your configured LLM provider credits.':'Agent disabled. Restart the local server with AGENT_ENABLED=true and provider credentials to use it.';
el('agent-form').addEventListener('submit',event=> {event.preventDefault(); if(!agentEnabled) return; task('Assistant is reading tool evidence…',async()=> {
  if(!el('credit-consent').checked) throw new Error('Acknowledge provider credit usage before sending.');
  el('credit-consent').checked=false;
  const body={message:el('message').value.trim()}; if(profile) body.profile_id=profile.id;
  if(!body.message) throw new Error('Enter a question.');
  const result=await request('/api/v1/agent/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  if(!result.data.response) throw new Error(errorText(result.data));
  const answer=el('agent-answer'); answer.hidden=false; answer.replaceChildren();
  answer.append(node('p',result.data.response.summary));
  for(const citation of result.data.response.citations || []) {const p=node('p');p.append(githubLink(citation.url,citation.url));answer.append(p);}
  answer.append(node('p',`Status: ${result.data.agent_status}. Tools: ${(result.data.response.tools_used || []).join(', ') || 'none'}.`,'small'));
  if(result.data.response.recommendations?.length) renderResults(result.data.response.recommendations,'Local fallback recommendations',true);
  notice(result.ok?'Assistant response ready.':`Partial response. ${(result.data.failure_codes || []).join(', ') || 'Provider unavailable'}.`,!result.ok);
  el('credit-consent').checked=false;
});});
request('/api/v1/health').then(({ok,data})=> {el('index-status').textContent=ok?`${data.issues_count} open issues · ${data.indexed_issues_count} embeddings · ${data.index_updated_at?'Last fetched '+new Date(data.index_updated_at).toLocaleString():'No ingestion yet'}`:'Index unavailable. Check the local server.';}).catch(()=>el('index-status').textContent='Unable to check the index.');
