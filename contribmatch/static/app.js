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
  const buttons = [...document.querySelectorAll('button:not(.starter button)')].map(button=>[button,button.disabled]);
  running=true; buttons.forEach(([button])=>button.disabled=true);
  el('busy').hidden=false; el('results').setAttribute('aria-busy','true'); notice(label);
  try { await action(); } catch(error) {notice(error.message, true);} finally {
    running=false; buttons.forEach(([button,disabled])=> {if(button.isConnected) button.disabled=disabled;});
    el('busy').hidden=true; el('results').setAttribute('aria-busy','false'); el('agent-submit').disabled=!agentEnabled; pagination();
  }
}
function filters() {
  const values = {};
  if (el('collection').value) values.repositories = el('collection').value;
  if(el('language').value.trim()) values.language=el('language').value.trim();
  if(el('max-age').value) values.max_age_days=el('max-age').value;
  if(el('unassigned').checked) values.unassigned_only='true';
  if(el('good-first').checked) values.good_first_issue_only='true';
  return values;
}
function showCollection() {
  const select = el('collection');
  const repos = select.value;
  el('workshop').querySelector('summary').textContent = repos
    ? 'Workshop · ' + select.selectedOptions[0].textContent : 'Workshop mode';
  el('members').textContent = repos
    ? repos.split(',').join(' · ') + '. Search, build a profile or apply filters to use this collection.'
    : 'Choose a collection, then search or build a profile. Use Apply filters to update existing results.';
}
el('collection').addEventListener('change', showCollection);
request('/api/v1/workshops').then(({ok, data}) => {
  if (!ok) throw new Error();
  const select = el('collection');
  for (const [name, repos] of Object.entries(data.collections)) {
    select.add(new Option(name, repos.join(',')));
  }
  const group = node('optgroup');
  group.label = 'Individual repositories';
  for (const repo of data.repositories) group.append(new Option(repo, repo));
  select.append(group);
  if (!data.repositories.length) el('members').textContent = 'Add open issues to the index to enable collections.';
}).catch(() => {
  el('members').textContent = 'Collections unavailable. Reload to try again.';
});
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
const issueProgress = new Map();
const savedIssues = new Map();
const savedKey = 'contribmatch.saved.v1';
const stages = ['Saved', 'In progress', 'Pull request opened', 'Merged'];

function updateMilestones() {
  const counts = stages.map(stage => Array.from(savedIssues.values()).filter(
    item => (item.stage || stages[0]) === stage).length);
  el('milestones').textContent = savedIssues.size
    ? 'Self-reported · ' + stages.map((stage, index) => stage + ' ' + counts[index]).join(' · ')
    : '';
}

function persistSaved() {
  try {
    if (!savedIssues.size) {
      sessionStorage.removeItem(savedKey);
      return;
    }
    const entries = Array.from(savedIssues.values(), item => ({
      item, steps: Array.from(issueProgress.get(item.html_url) || [])
    }));
    sessionStorage.setItem(savedKey, JSON.stringify(entries));
  } catch {
    notice('Tab storage unavailable. Changes may be lost on reload.', true);
  }
}

function restoreSaved() {
  try {
    const entries = JSON.parse(sessionStorage.getItem(savedKey) || '[]');
    for (const {item, steps} of entries) {
      const id = item.github_id ?? item.issue_id;
      if (!Number.isSafeInteger(id) || id < 1 ||
          typeof item.html_url !== 'string' || !Array.isArray(item.labels)) continue;
      savedIssues.set(item.html_url, item);
      issueProgress.set(item.html_url, new Set(steps.filter(step => [0, 1, 2].includes(step))));
    }
  } catch {
    notice('Could not restore all saved issues from this tab.', true);
  }
  renderSaved();
}

function saveButton(item, inList=false) {
  const button = node('button', undefined, 'secondary save-issue');
  button.type = 'button';
  button.dataset.url = item.html_url;
  button.textContent = inList ? 'Remove' : savedIssues.has(item.html_url) ? 'Unsave issue' : 'Save issue';
  button.addEventListener('click', () => {
    const {issue_id, html_url, repo, number, title, labels} = item;
    if (savedIssues.has(html_url)) savedIssues.delete(html_url);
    else savedIssues.set(html_url, {issue_id, github_id:item.github_id, html_url, repo, number, title, labels});
    renderSaved();
    persistSaved();
    if (inList) el('saved-count').focus();
  });
  return button;
}

function renderSaved() {
  updateMilestones();
  el('saved-count').textContent = 'Saved issues · ' + savedIssues.size;
  const list = el('saved-list');
  list.replaceChildren();
  if (!savedIssues.size) list.append(node('p', 'Choose “Save issue” on a result to add it here.'));
  for (const item of savedIssues.values()) {
    const entry = node('article', undefined, 'saved-entry');
    const stage = node('select');
    for (const name of stages) stage.add(new Option(name, name));
    stage.value = stages.includes(item.stage) ? item.stage : stages[0];
    stage.addEventListener('change', () => {
      item.stage = stage.value;
      updateMilestones();
      persistSaved();
    });
    const progress = node('label', 'Contribution stage');
    progress.append(stage);
    entry.append(node('p', item.repo + ' · #' + item.number, 'meta'),
      githubLink(item.html_url, item.title), progress, startChecklist(item), saveButton(item, true));
    list.append(entry);
  }
  for (const button of el('results').querySelectorAll('.save-issue')) {
    button.textContent = savedIssues.has(button.dataset.url) ? 'Unsave issue' : 'Save issue';
  }
}

function firstStep(item) {
  const hints = [item.title, ...(item.labels || [])].join(' ');
  if (/\b(docs?|documentation|readme|typo)\b/i.test(hints))
    return 'Find the affected passage and draft a corrected example or sentence.';
  if (/\b(tests?|testing|pytest|coverage)\b/i.test(hints))
    return 'Run the closest existing test and identify a missing case.';
  if (/\b(bug|crash|regression|error)\b/i.test(hints))
    return 'Reproduce the problem and record the expected and actual behavior.';
  return 'Find a related example in the repository and describe the smallest change you could make.';
}

// Keep checks in memory only. A new page must not imply it verified GitHub.
const githubChecks = new Map();
function notifyPanels(url) {
  for (const panel of document.querySelectorAll('.starter[data-url]')) {
    if (panel.dataset.url === url) panel.dispatchEvent(new Event('progresschange'));
  }
}

function startChecklist(item) {
  const panel = node('details', undefined, 'starter');
  const summary = node('summary');
  const status = node('p', 'Check for recent claims in the discussion before starting.', 'small');
  status.setAttribute('role', 'status');
  const refresh = node('button', 'Check GitHub now', 'secondary');
  refresh.type = 'button';
  const links = node('div', undefined, 'starter-links');
  links.append(githubLink(item.html_url, 'Issue discussion'),
    githubLink('https://github.com/' + item.repo, 'Repository'));
  refresh.addEventListener('click', async () => {
    const previous = githubChecks.get(item.html_url);
    if (previous?.pending) return;
    const check = {...previous, pending:true, error:null};
    githubChecks.set(item.html_url, check);
    notifyPanels(item.html_url);
    try {
      const path = item.github_id
        ? 'global/start?' + new URLSearchParams({repo:item.repo, number:item.number, github_id:item.github_id})
        : item.issue_id + '/start';
      const {ok, data} = await request('/api/v1/search/' + path, {cache:'no-store'});
      if (!ok) throw new Error(errorText(data));
      check.time = new Date().toLocaleString();
      check.guide = data.guide;
      check.label = data.state === 'closed' ? 'Closed' : data.assignees ? 'Assigned' : 'Unassigned';
      if (data.state === 'closed') check.message = 'Closed · Choose another issue.';
      else if (data.assignees) check.message = 'Open · Already assigned. Ask before joining.';
      else check.message = 'Open · Unassigned. Check recent comments for anyone already working on it.';
    } catch (error) {
      check.error = error.message;
    } finally {
      check.pending = false;
      if (githubChecks.get(item.html_url) === check) notifyPanels(item.html_url);
    }
  });
  panel.append(summary, links, refresh, status);
  const steps = ['Confirm the issue is open and available in the discussion.',
    'Read the contribution guide or README for setup instructions.', firstStep(item)];
  panel.dataset.url = item.html_url;
  function update() {
    const completed = issueProgress.get(item.html_url) || new Set();
    summary.textContent = 'Start this issue · ' + completed.size + '/' + steps.length;
    const check = githubChecks.get(item.html_url);
    if (check) {
      refresh.disabled = check.pending;
      if (check.label) summary.textContent += ' · ' + check.label + ' at last check';
      if (check.error) summary.textContent += ' · Refresh failed';
      status.textContent = [
        check.pending ? 'Checking GitHub…' : check.error,
        check.message && check.message + ' Checked ' + check.time + '.'
      ].filter(Boolean).join(' ');
      const guide = links.querySelector('.guide');
      if (guide?.getAttribute('href') !== check.guide) {
        guide?.remove();
        if (check.guide) {
          const link = githubLink(check.guide, 'Contribution guide');
          link.className = 'guide';
          links.append(link);
        }
      }
    }
    panel.querySelectorAll('input').forEach((box, index) => box.checked = completed.has(index));
  }
  panel.addEventListener('progresschange', update);
  steps.forEach((text, index) => {
    const label = node('label');
    const checkbox = node('input');
    checkbox.type = 'checkbox';
    checkbox.addEventListener('change', () => {
      const completed = issueProgress.get(item.html_url) || new Set();
      if (checkbox.checked) completed.add(index);
      else completed.delete(index);
      if (completed.size) issueProgress.set(item.html_url, completed);
      else issueProgress.delete(item.html_url);
      notifyPanels(item.html_url);
      if (savedIssues.has(item.html_url)) persistSaved();
    });
    label.append(checkbox, node('span', text));
    panel.append(label);
  });
  update();
  return panel;
}

function emptyResults(personalized) {
  const empty = node('div', undefined, 'empty');
  const view = activeView;
  if (!view) {
    if (personalized) {
      empty.textContent = 'No fallback matches found. Try searching for a skill directly.';
      return empty;
    }
    empty.textContent = profile ? 'Looking for matches…' : 'Search for a topic or create a profile to find issues.';
    return empty;
  }
  const applied = view.filters;
  if (!Object.keys(applied).length) {
    if (view.mode === 'global') {
      empty.textContent = 'No open GitHub issues found. Try fewer keywords or a broader topic.';
      return empty;
    }
    empty.textContent = view.kind === 'search'
      ? 'No results yet. Try a broader term for “' + view.query + '” or check the index status above.'
      : 'No matches found. Try searching for a skill directly or check the index status above.';
    return empty;
  }
  empty.append(node('p', 'No results yet. Remove one filter and try again with the others.'));
  const actions = node('div', undefined, 'labels');
  const collection = Array.from(el('collection').options).find(option => option.value === applied.repositories);
  const options = [
    ['repositories', 'collection', collection?.textContent || 'Repository collection'],
    ['language', 'language', applied.language],
    ['max_age_days', 'max-age', 'Updated within ' + applied.max_age_days + ' days'],
    ['unassigned_only', 'unassigned', 'Unassigned only'],
    ['good_first_issue_only', 'good-first', 'Good first issue label only']
  ];
  for (const [key, id, label] of options) {
    if (!applied[key]) continue;
    const button = node('button', 'Remove ' + label, 'secondary');
    button.type = 'button';
    button.addEventListener('click', () => task('Updating results…', async () => {
      const remaining = {...applied};
      delete remaining[key];
      await loadResults({...view, filters:remaining, batch:null});
      // Preserve any edits made since the last search.
      if (filters()[key] === applied[key]) {
        const control = el(id);
        if (control.type === 'checkbox') control.checked = false;
        else control.value = '';
        if (key === 'repositories') showCollection();
      }
      el('results-heading').tabIndex = -1;
      el('results-heading').focus();
    }));
    actions.append(button);
  }
  empty.append(actions);
  return empty;
}

function renderResults(items, title, personalized=false) {
  el('results-heading').textContent=title; el('result-count').textContent=`${items.length} results`; el('results').replaceChildren();
  if(!items.length) {el('results').append(emptyResults(personalized)); return;}
  for(const item of items) {
    const card=node('article',undefined,'card'); card.append(node('p',`${item.repo} · #${item.number}`,'meta'));
    const heading=node('h3'); heading.append(githubLink(item.html_url,item.title)); card.append(heading);
    const description=item.explanation || item.snippet; if(description) card.append(node('p',description));
    const labels=node('div',undefined,'labels'); for(const label of item.labels || []) labels.append(node('span',label,'tag')); card.append(labels);
    const badges=node('div',undefined,'labels snapshot-badges');
    if(item.language) badges.append(node('span',item.language,'tag'));
    if(item.freshness_bucket) badges.append(node('span',`${item.freshness_bucket} update · snapshot`,'tag'));
    if(Number.isInteger(item.assignee_count)) badges.append(node('span',`${item.assignee_count} assignees · ${item.github_id ? 'GitHub search' : 'snapshot'}`,'tag'));
    if(personalized) badges.append(node('span',`Difficulty: ${item.difficulty || 'unknown'}`,'tag'));
    card.append(badges);
    if (item.github_id && !item.issue_id) {
      if (personalized) {
        card.append(node('p', item.snippet), scoreBreakdown(item));
      }
      card.append(startChecklist(item), saveButton(item));
      el('results').append(card);
      continue;
    }
    card.append(node('p',`${personalized?'Heuristic match score':'RRF score'}: ${Number(item.match_score).toFixed(4)} · not a probability`,'score'));
    if(personalized && item.score_components) card.append(scoreBreakdown(item));
    const fetched=new Date(item.indexed_at);
    if(!Number.isNaN(fetched.getTime())) card.append(node('p',`${Date.now()-fetched.getTime()>86400000?'Older snapshot · ':''}Fetched ${fetched.toLocaleString()}. Check GitHub for current status.`,'small'));
    card.append(startChecklist(item));
    const ask=node('button','Ask about this issue','secondary'); ask.type='button'; ask.disabled=!agentEnabled;
    ask.addEventListener('click',()=> {if(running) return; el('message').value=`Use ${profile?'explain_match':'analyze_difficulty'} for local issue_id ${item.issue_id}${profile?` and profile_id ${profile.id}`:''}. Explain the evidence for ${item.repo} GitHub issue #${item.number}, and cite its URL. Do not infer difficulty without evidence.`; el('assistant').scrollIntoView(); el('message').focus();});
    card.append(saveButton(item), ask); el('results').append(card);
  }
}
async function loadResults(view, offset=0) {
  const globalSearch = view.mode === 'global';
  const params = new URLSearchParams(view.filters);
  const personalized=view.kind==='recommend';
  let path = personalized ? '/api/v1/recommend/' + view.profileId : '/api/v1/search';
  if (globalSearch && personalized) {
    if (!view.batch) {
      const result = await request(path + '/global?' + params, {cache:'no-store'});
      if (!result.ok) throw new Error(errorText(result.data));
      view = {...view, batch:result.data};
    }
    const {recommendations, language, topic, incomplete} = view.batch;
    const items = recommendations.slice(offset, offset + pageSize);
    activeView = view;
    pageOffset = offset;
    hasMore = offset + items.length < recommendations.length;
    renderResults(items, 'Global matches for your profile', true);
    el('page-status').textContent = items.length
      ? `Page ${offset/pageSize+1} · ${offset+1}–${offset+items.length} of ${recommendations.length}` : 'No matches';
    pagination();
    const scope = [language, topic, view.filters.good_first_issue_only && 'good first issue'].filter(Boolean).join(' · ');
    notice(`Ranked ${recommendations.length} GitHub issues locally for ${scope}.` +
      (incomplete ? ' GitHub returned partial results.' : '') +
      (el('collection').value ? ' Workshop collections apply only to local matches.' : ''));
    return;
  }
  if (globalSearch) {
    if (view.query.length > 256) throw new Error('Shorten your GitHub query to 256 characters.');
    path += '/global';
    params.set('page', String(1 + offset/pageSize));
  } else {
    params.set('limit', String(pageSize));
    params.set('offset', String(offset));
    if (!personalized) params.set('mode', view.mode);
  }
  if (!personalized) params.set('q', view.query);
  const result=await request(path+'?'+params);
  if(!result.ok) throw new Error(errorText(result.data));
  const items=personalized?result.data.recommendations:result.data.results;
  activeView=view; pageOffset=offset; hasMore=result.data.has_more;
  renderResults(items,globalSearch?'Global GitHub issues':personalized?'Matches for your profile':'Search results',personalized);
  el('page-status').textContent=items.length?`Page ${Math.floor(offset/pageSize)+1} · ${offset+1}–${offset+items.length}`:'No matches';
  pagination();
  if (globalSearch) {
    notice('Public GitHub results in GitHub search order.' +
      (el('collection').value ? ' Workshop collection ignored in global mode.' : '') +
      (result.data.incomplete ? ' GitHub returned partial results. Try a narrower search.' : ''));
    return;
  }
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
  const globalMatches = event.submitter?.id === 'global-matches';
  const applied = filters();
  if (globalMatches) {
    delete applied.repositories;
    notice('Finding public GitHub issues and ranking them locally…');
  }
  await loadResults({kind:'recommend',profileId:profile.id,filters:applied,mode:globalMatches?'global':'local'});
});});
for(const button of document.querySelectorAll('[data-preset]')) button.addEventListener('click',()=> {
  if(running) return;
  el('username').value=''; el('skills').value=button.dataset.preset==='python'?'Python, pytest, FastAPI, testing':'Rust, cargo, command line tools';
  el('experience').value='beginner'; el('profile-form').requestSubmit();
});
el('search-form').addEventListener('submit',event=> {event.preventDefault(); task('Searching the local index…',async()=> {
  const query=el('query').value.trim(); if(!query) throw new Error('Enter a search query.');
  const mode = el('mode').value, applied = filters();
  if (mode === 'global') {
    notice('Searching public GitHub issues…');
    delete applied.repositories;
  }
  await loadResults({kind:'search',query,mode,filters:applied});
});});
el('filter-form').addEventListener('submit',event=> {event.preventDefault(); task('Applying snapshot filters…',async()=> {
  if(!activeView) throw new Error('Search or create a profile before applying filters.');
  const applied = filters();
  if (activeView.mode === 'global') delete applied.repositories;
  await loadResults({...activeView,filters:applied,batch:null});
});});
for(const [id,delta] of [['previous-page',-pageSize],['next-page',pageSize]]) el(id).addEventListener('click',()=>task('Loading page…',()=>loadResults(activeView,pageOffset+delta)));
el('new-conversation').addEventListener('click',()=> {if(!running) {clearConversation(); notice('New conversation started. Previous server history expires or is removed by session reset.');}});
el('reset-session').addEventListener('click',()=>task('Resetting your session…',async()=> {
  const result=await request('/api/v1/session/reset',{method:'POST'});
  if(!result.ok) throw new Error(errorText(result.data));
  profile=null; clearConversation(); activeView=null; pageOffset=0; hasMore=false;
  issueProgress.clear();
  githubChecks.clear();
  el('filter-form').reset();
  el('search-form').reset();
  showCollection();
  el('workshop').open = false;
  savedIssues.clear();
  renderSaved();
  el('shortlist').open = false;
  el('profile-summary').hidden=true; el('profile-summary').replaceChildren(); el('profile-form').reset();
  renderResults([],'Find an issue that fits'); notice('Session reset. Active profiles and chat history deleted.');
  persistSaved();
}));
restoreSaved();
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
