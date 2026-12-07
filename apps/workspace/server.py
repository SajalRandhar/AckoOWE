import argparse
import hashlib
import hmac
import json
import re
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

from agents.journey_mapping.mapper import map_journey
from agents.journey_mapping.github_source import PinnedJourneySources, inspect_python
from agents.journey_mapping.product_mapper import build_review
from agents.trace_conversation.diagnosis import diagnose
from agents.pulse_clustering.classifier import VERSION as CLASSIFIER_VERSION, classify
from config.settings import Settings, load_settings
from core.contracts import IssueScope
from core.discovery_intake import scope_intent
from core.identity import DEMO_EMPLOYEE, Principal
from core.investigation import InvestigationService
from core.skill_routing import SkillCatalog
from agents.trace_conversation.assistant import (
    VERSION as TRACE_ASSISTANT_VERSION, InvalidTraceReply, answer as trace_answer, demo_completion,
)
from core.model_access import ModelAccess, credential_status
from core.pulse import find_node, summarize
from core.pulse_updates import PulseUpdates
from core.workspace_settings import settings_catalog
from domains.support.discovery_catalog import match_api, match_intent
from domains.support.fixtures import (
    END, ISSUES, PORTFOLIOS, SOURCE_VERSION, START, TAXONOMY_VERSION, add_draft_suggestions,
    apply_assignments, clustering_input, records,
)
from integrations.bigquery_access import BigQueryAccess
from integrations.github_cli import GitHubCLI
from integrations.github_identity import GitHubIdentity
from integrations.github_mcp import GitHubMCP
from integrations.github_trace import GitHubSourceError, GitHubTrace, SYMPTOM_TERMS
from integrations.journey_sources import JourneySources
from integrations.trace_code import inspect_checkout, pasted_source, terms
from integrations.model_providers import configured_gateways
from integrations.google_data_access import GOOGLE_DATA_SCOPES, GoogleFileAccess
from integrations.google_identity import GoogleGrant, GoogleIdentity
from memory.accounts import Accounts
from memory.github_accounts import GitHubAccounts
from memory.investigations import InvestigationStore
from memory.related_traces import find_related
from memory.trace_conversations import TraceConversations
from memory.ownership import OwnershipDraftStore
from memory.pulse import PulseSnapshotStore

STATIC = Path(__file__).parent / 'static'
ASSETS = {
    '/': ('index.html', 'text/html'), '/pulse.css': ('pulse.css', 'text/css'), '/pulse.js': ('pulse.js', 'text/javascript'),
    '/home.css': ('home.css', 'text/css'),
    '/settings.css': ('settings.css', 'text/css'), '/settings.js': ('settings.js', 'text/javascript'),
    '/model-selection.js': ('model-selection.js', 'text/javascript'),
    '/trace.css': ('trace.css', 'text/css'), '/trace.js': ('trace.js', 'text/javascript'),
    '/trace-conversation.js': ('trace-conversation.js', 'text/javascript'),
    '/vendor/dagre-3.1.4.min.js': ('vendor/dagre-3.1.4.min.js', 'text/javascript'),
    '/brand/acko-symbol.svg': ('brand/acko-symbol.svg', 'image/svg+xml'),
    '/brand/acko-wordmark.svg': ('brand/acko-wordmark.svg', 'image/svg+xml'),
}


def make_handler(store: InvestigationStore, settings: Settings | None = None, identity=None, gateway=None, model_gateways=None, bigquery=None):
    settings = settings or Settings()
    accounts = Accounts(store.path)
    snapshots = PulseSnapshotStore(store.path)
    updates = PulseUpdates(snapshots)
    ownership = OwnershipDraftStore(store.path)
    if identity is None and settings.auth_mode == 'google':
        identity = GoogleIdentity(settings)
    if bigquery is None and settings.bigquery_project:
        bigquery = BigQueryAccess(settings.bigquery_project, settings.bigquery_view,
                                 settings.bigquery_location, settings.bigquery_service_account,
                                 settings.bigquery_service_account_file)
    google_sources = {name: GoogleFileAccess(name, file_id) for name, file_id in (
        ('drive', settings.drive_file_id), ('sheets', settings.sheets_file_id)) if file_id}
    if bigquery:
        google_sources['bigquery'] = bigquery
    managed_bigquery = bool(bigquery and settings.bigquery_service_account)
    managed_check_id = 'workspace:bigquery'
    oauth_sources = {name: source for name, source in google_sources.items() if not (name == 'bigquery' and managed_bigquery)}
    data_scopes = tuple(GOOGLE_DATA_SCOPES[source] for source in oauth_sources)
    connection_worker = ThreadPoolExecutor(max_workers=3, thread_name_prefix='connection-check') if google_sources else None
    access = None
    trace_access = None
    if settings.auth_mode == 'google':
        gateways = configured_gateways(settings, gateway) if model_gateways is None else model_gateways
        if gateways:
            access = ModelAccess(accounts, gateways, settings.encryption_key)
            trace_access = (access if model_gateways is not None else ModelAccess(accounts,
                            configured_gateways(settings, gateway, timeout=settings.trace_model_timeout), settings.encryption_key))
    catalog = [{'name': 'All', 'connected': True}, *PORTFOLIOS]
    portfolios = {item['name']: item for item in catalog}
    demo = settings.auth_mode == 'demo'
    reader = JourneySources(store.path.parent, settings.discovery_repository, use_fixtures=demo)
    skills = SkillCatalog()
    conversations = TraceConversations(store.path)
    github_identity = GitHubIdentity(settings) if settings.github_client_id else None
    github_accounts = GitHubAccounts(store.path, settings.encryption_key, github_identity) if github_identity else None
    github_mcp = GitHubMCP(settings.github_mcp_binary) if settings.github_mcp_binary else None
    github = GitHubTrace(github_accounts.token, github_identity.repository_access, github_mcp, inspect_code=inspect_python) if github_accounts else None

    github_cli = GitHubCLI(settings.github_cli_binary, settings.github_cli_login) if settings.github_cli_binary else None
    cli_binding = f'cli:{settings.github_cli_email}:{settings.github_cli_login.casefold()}'
    if github_cli:
        github = GitHubTrace(github_cli.session, github_cli.repository_access, request=github_cli.request, inspect_code=inspect_python)

    def cli_operator(employee):
        return bool(github_cli and employee.email.casefold() == settings.github_cli_email)

    def github_allowed(employee):
        if github_cli:
            return cli_operator(employee)
        return bool(github_accounts and github_accounts.login(employee.id))

    def github_principal(employee):
        if github_cli:
            return cli_binding if cli_operator(employee) else ''
        return employee.id if github else ''

    def run_trace(scope, progress, owner_id):
        source = reader.available_source(scope)
        online = github is not None and bool(scope.github_principal)
        if online:
            online = scope.github_principal == cli_binding if github_cli else not scope.github_principal.startswith('cli:')
        plan = skills.trace(scope, 'the ACKO GitHub organization' if online else source, github=online)
        for step in plan['steps']:
            progress({'label': f"{step['label']} · {step['reason']}",
                      'status': step['status']})
        hits = github.inspect(scope, progress) if online else []
        if not online and not demo:
            detail = ('GitHub CLI is bound to the configured local operator.'
                      if github_cli else 'Connect an authorized GitHub source for this Trace.')
            progress({'label': detail, 'status': 'blocked'})
        result = map_journey(scope, reader if source else PinnedJourneySources(hits) if hits else None, progress)
        if hits:
            result['github_sources'] = [{key: value for key, value in hit.items() if key not in {'code', 'static_paths'}} for hit in hits]
            if result['status'] == 'needs_sources':
                result.update(status='code_only', repo_is_synthetic=False, evidence_version='github-source-v1',
                              finding='Trace inspected committed ACKO code and pinned the matching files. Review the implementation in Conversation. Runtime evidence is still needed to confirm customer outcomes.')
        if not demo:
            warehouse = {'status': 'unavailable', 'detail': 'No support query adapter is configured for this Trace.'}
            support_reader = getattr(bigquery, 'trace_support', None) if managed_bigquery else None
            if support_reader:
                keywords = sorted(terms(scope.reason) - SYMPTOM_TERMS)[:6]
                progress({'label': 'Checking support demand in BigQuery', 'status': 'running'})
                warehouse = support_reader(scope, keywords)
                progress({'label': warehouse['detail'], 'status': 'complete' if warehouse['status'] == 'observed' else 'blocked'})
            complete = None
            guidance = []
            approved = settings.trace_repo_model_provider
            if hits and approved and trace_access and owner_id:
                principal = Principal(owner_id, '', '')
                profile = trace_access.status(principal)
                models = profile['providers'].get(approved, {}).get('models', [])
                if models:
                    preferred = profile['selected_model'] if profile['provider'] == approved else None
                    model = preferred if preferred in models else models[0]
                    trace_access.validate_selection(principal, approved, model)
                    complete = lambda instructions, prompt: trace_access.complete(principal, approved, model, instructions, prompt)
                    for skill in ('owe-github-code-intelligence', 'owe-journey-discovery'):
                        item = skills.skills[skill]
                        guidance.append({key: item[key] for key in ('name', 'version', 'scope_owner', 'non_scope')})
                    progress({'label': 'Analyzing pinned code with the approved model', 'status': 'running'})
            try:
                result['diagnosis'] = diagnose(scope, hits, warehouse, complete=complete, guidance=guidance)
            except Exception:
                result['diagnosis'] = diagnose(scope, hits, warehouse)
                progress({'label': 'Model analysis did not finish. Saved the source candidates and next check.', 'status': 'blocked'})
            if hits and not complete:
                progress({'label': 'Pinned code candidates. Model analysis requires an approved provider and a connected model.',
                          'status': 'blocked'})
            if result.get('stages') and result.get('repo_is_synthetic') is False and result['diagnosis']['status'] != 'Code hypothesis':
                diagnosis = result['diagnosis']
                entry = result['stages'][0]
                diagnosis.update(location=f"{result['repository']} · {entry['function'] or entry['label']}. "
                                          "The route and its direct calls were resolved from code.",
                                 status='Code path resolved',
                                 next_step=f"Check runtime evidence for {entry['label']} and its downstream transitions.")
            progress({'label': 'Saved problem, likely location, and proposed next check', 'status': 'complete'})
        else:
            warehouse = {'status': 'unavailable', 'detail': 'This Trace uses synthetic examples.'}
            result['diagnosis'] = diagnose(scope, (), warehouse)
            if result.get('stages'):
                result['diagnosis'].update(status='Synthetic example', location=result['finding'],
                                           next_step='Compare each state with the example observations and check where the evidence runs out.')
        summary = result['diagnosis']
        if review := build_review(scope, result, summary):
            result['product_journey'] = review
            progress({'label': 'Product Journey Mapper assembled the journey review', 'status': 'complete'})
        return {**result, 'skill_plan': plan}

    service = InvestigationService(store, run_trace, with_owner=True)
    service.resume()

    def snapshot_key(lob: str) -> str:
        return '|'.join(('synthetic', SOURCE_VERSION, TAXONOMY_VERSION, START, END, lob))

    def profile(employee):
        return access.status(employee) if access else credential_status(accounts, employee, demo=demo, providers=())

    def build_snapshot(lob: str, employee=None, model=None, provider=None):
        tickets, escalations = records()
        classification = 'seed' if employee is None else 'data_only'
        plan = skills.pulse(classify=bool(employee and lob in {'All', 'Motor'}), fixture=demo)
        if plan['steps']:
            examples, paths = clustering_input()
            if demo:
                assignments = dict(zip(examples, paths, strict=True))
                classification = 'demo'
            else:
                assignments = classify(examples, paths, lambda instructions, prompt: access.complete(employee, provider, model, instructions, prompt))
                classification = provider
            tickets = apply_assignments(tickets, assignments)
        return {
            **add_draft_suggestions(summarize(ISSUES, tickets, escalations, lob)),
            'start': START, 'end': END, 'source_version': SOURCE_VERSION, 'taxonomy_version': TAXONOMY_VERSION,
            'classification': classification, 'model': model if classification == provider else None,
            'classifier_version': CLASSIFIER_VERSION,
            'skill_plan': plan,
        }

    def with_portfolio(snapshot: dict, lob: str):
        return {**snapshot, 'portfolio': lob, 'portfolios': list(portfolios),
                'portfolio_catalog': catalog, 'source_connected': portfolios[lob]['connected']}

    def pulse(lob: str):
        if not portfolios[lob]['connected']:
            return with_portfolio({'issues': [], 'refreshed_at': None}, lob)
        scope = snapshot_key(lob)
        stored = snapshots.get(scope)
        return with_portfolio(stored or snapshots.publish(scope, build_snapshot(lob)), lob)

    def selected_node(data: dict):
        portfolio = data.get('portfolio')
        path = data.get('path', [])
        if not isinstance(portfolio, str) or portfolio not in portfolios or not isinstance(path, list) or any(not isinstance(part, str) for part in path):
            return None
        cached = snapshots.get(snapshot_key(portfolio))
        if cached is None or data.get('snapshot') != cached['refreshed_at']:
            return None
        issue = next((item for item in cached['issues'] if item['id'] == data.get('issue_id')), None)
        node = find_node(issue, path) if issue else None
        return (issue, node) if node else None

    def draft_fields(data: dict) -> dict | None:
        fields = {}
        for field, limit in (('outcome', 320), ('proof', 320), ('timeframe', 100)):
            value = data.get(field, '')
            if not isinstance(value, str) or len(value.strip()) > limit or (field != 'timeframe' and not value.strip()):
                return None
            fields[field] = value.strip()
        return fields

    def ownership_scope(run: dict):
        scope = run['scope']
        if scope.get('intent'):
            return f"trace:{run['id']}", []
        return scope['id'], scope.get('cluster_path', [])

    def finish_connection_check(identity_id, source, binding, token):
        try:
            result = source.check(token)
        except Exception:
            result = 'unavailable'
        accounts.record_connection_check(identity_id, binding, result)

    def schedule_google_checks(employee, grant):
        for name, source in oauth_sources.items():
            token = grant.for_scope(GOOGLE_DATA_SCOPES[name])
            binding = source.binding
            accounts.record_connection_check(employee.id, binding, 'checking' if token else 'cancelled')
            if token:
                connection_worker.submit(finish_connection_check, employee.id, source, binding, token)

    def close_workers():
        service.close()
        if connection_worker:
            connection_worker.shutdown(wait=True)

    class Handler(BaseHTTPRequestHandler):
        close_trace_worker = staticmethod(close_workers)

        def respond(self, status, body, content_type):
            self.send_response(status)
            self.send_header('Content-Type', f'{content_type}; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Referrer-Policy', 'same-origin' if content_type == 'text/html' else 'no-referrer')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            self.wfile.write(body)

        def json_response(self, status, data):
            self.respond(status, json.dumps(data).encode(), 'application/json')

        def discover(self, scope, employee, parent_id=None):
            run = service.schedule(replace(scope, github_principal=github_principal(employee)), employee.id, parent_id)
            if run is None:
                return self.json_response(429, {'error': 'Your discovery queue is full. Let an active run finish and try again.'})
            return self.json_response(202, run)

        def include_trace_context(self, run):
            issue_id, path = ownership_scope(run)
            draft = ownership.get(run['owner_id'], issue_id, path)
            result = run.get('result')
            if result and 'product_journey' not in result:
                scope = IssueScope(**run['scope'])
                summary = result.get('diagnosis') or diagnose(
                    scope, (), {'status': 'unavailable', 'detail': 'This saved run has no warehouse receipt.'})
                review = build_review(scope, result, summary)
                if review:
                    run = {**run, 'result': {**result, 'product_journey': review}}
            return {**run, 'ownership': draft} if draft else run

        def trace_conversation(self, employee, data):
            run_id = data.get('id')
            run = store.get(run_id) if isinstance(run_id, str) else None
            if not run or run['owner_id'] != employee.id:
                return self.json_response(404, {'error': 'Trace not found.'})
            result = run.get('result')
            if not result:
                return self.json_response(409, {'error': 'Wait for discovery to finish before asking a question.'})
            question = data.get('question')
            requested = data.get('skills', [])
            if (not isinstance(question, str) or not 1 <= len(question.strip()) <= 2400
                    or not isinstance(requested, list) or len(requested) > 5
                    or any(not isinstance(slug, str) or slug not in skills.skills for slug in requested)):
                return self.json_response(400, {'error': 'Enter a short question and choose up to five available skills.'})

            attachment = None
            if 'code' in data:
                if demo:
                    return self.json_response(400, {'error': 'Use a connected model to analyze supplied code.'})
                try:
                    attachment = pasted_source(data.get('code_filename'), data['code'])
                except ValueError as error:
                    return self.json_response(400, {'error': str(error)})

            if demo:
                provider, model = 'demo', 'Evidence preview'
                complete = demo_completion
            else:
                if trace_access is None:
                    return self.json_response(400, {'error': 'Connect a provider in Settings to ask a question.'})
                try:
                    selection = trace_access.validate_selection(employee, data.get('provider'), data.get('model'))
                except ValueError as error:
                    return self.json_response(400, {'error': str(error)})
                provider, model = selection.provider, selection.model
                def complete(instructions, prompt):
                    return trace_access.complete(employee, provider, model, instructions, prompt)

            scope = IssueScope(**run['scope'])
            candidates = skills.trace(replace(scope, intent=question), None, github=bool(result.get('github_sources')))['steps']
            names = list(dict.fromkeys(requested or [step['skill'] for step in candidates]))[:5]
            guidance = [{key: skills.skills[slug][key] for key in ('name', 'version', 'scope_owner', 'non_scope')}
                        for slug in names]
            repository = settings.discovery_repository if provider == settings.trace_repo_model_provider else None
            use_github = (github_allowed(employee) and provider == settings.trace_repo_model_provider
                          and bool(result.get('github_sources')))
            github_binding = cli_binding if github_cli else f'ackotech:{settings.github_installation_id}'
            source_binding = github_binding if use_github else str(repository) if repository else ''
            saved_review_only = bool(result.get('github_sources') and not use_github and not repository and not attachment)
            repo_scope = hashlib.sha256(source_binding.encode()).hexdigest() if source_binding else None
            configuration = {'provider': 'local' if saved_review_only else provider,
                             'model': 'Saved Trace review' if saved_review_only else model, 'skills': names, 'automatic': not requested,
                             'catalog_version': skills.version, 'assistant_version': TRACE_ASSISTANT_VERSION,
                             'evidence_version': result.get('evidence_version'), 'repo_scope': repo_scope}
            turn = conversations.begin(employee.id, run_id, question.strip(), configuration)
            if not turn:
                return self.json_response(409, {'error': 'This Trace already has an answer in progress.'})

            def record(title, detail, status='complete', links=()):
                conversations.record(turn, title, detail, status, links)

            phase = 'Preparing the question'
            try:
                record('Scoped the question', 'Using this Trace’s problem and your follow-up.')
                record('Selected skills', ('Matched the question to ' if not requested else 'Using your selection: ')
                       + ', '.join(name.removeprefix('owe-').replace('-', ' ') for name in names))
                if saved_review_only:
                    saved = result.get('diagnosis') or {}
                    detail = ('This reply uses the saved Trace review. Choose the source-approved provider to analyze the pinned code.'
                              if settings.trace_repo_model_provider and github_allowed(employee) else
                              'This reply uses the saved Trace review. The current connection cannot send private code excerpts to a model.')
                    evidence = [{'kind': 'code', 'label': item['label'], 'source': item['source'], 'url': item['url']}
                                for item in result['github_sources'][:4]]
                    record('Read the saved Trace review', detail)
                    conversations.finish(turn, {
                        'answer': saved.get('location') or 'Trace has pinned GitHub references. The failing step remains unverified.',
                        'next_step': saved.get('next_step') or 'Confirm the relevant handler and compare it against an observed occurrence.',
                        'evidence': evidence, 'source_note': detail,
                        'basis': saved.get('basis') or '',
                    })
                    return self.json_response(200, conversations.recent(employee.id, run_id))
                phase = 'Searching saved Traces'
                record(phase, 'Looking for finished investigations in your local history.', 'working')
                memory = find_related(store.path, employee.id, run, question, provider,
                                      repo_scope=None if use_github else repo_scope, demo=demo)
                related = [item for item in memory['matches'] if item['reused']]
                matches = [{key: item[key] for key in ('id', 'title', 'reason', 'reused')} for item in memory['matches']]
                record('Searched local history', f"Checked {memory['scanned']} prior traces. Found {len(matches)} related results to show and selected {len(related)} grounded findings for context.", links=matches)
                history = conversations.recent(employee.id, run_id, limit=9)
                code = [attachment] if attachment else []
                source_note = ''
                context_run = run
                if not demo:
                    source_note = 'Analyzed code you provided.' if attachment else ''
                    if attachment:
                        record('Read your code attachment', attachment['source'])
                    if result.get('repo_is_synthetic') or (result.get('git_revision') and provider != settings.trace_repo_model_provider):
                        context_run = {**run, 'result': {'warehouse': (result.get('diagnosis') or {}).get('warehouse')}}
                    history = [entry for entry in history if entry['configuration']['provider'] == provider
                               and entry['configuration']['assistant_version'] in {'1.1.0', TRACE_ASSISTANT_VERSION}
                               and ((repo_scope and not use_github and entry['configuration'].get('repo_scope') == repo_scope)
                                    or (not entry['configuration'].get('repo_scope') and not any(
                                        ' @ ' in item['source'] or item.get('state')
                                        for item in (entry['reply'] or {}).get('evidence', []))))]
                    if use_github:
                        phase = 'Reopening pinned GitHub evidence'
                        record(phase, 'Checking source access and reopening the committed files from discovery.', 'working')
                        try:
                            excerpts = github.reopen(result['github_sources'], replace(scope, github_principal=github_principal(employee)))
                            code.extend(excerpts)
                            source_note = f'Read {len(excerpts)} pinned ACKO GitHub excerpts.'
                            record('Read GitHub evidence', source_note, 'complete' if excerpts else 'needs_input')
                        except GitHubSourceError as error:
                            source_note = str(error)
                            record('GitHub evidence unavailable', source_note, 'needs_input')
                    elif repository:
                        phase = 'Searching Git'
                        record(phase, f'Reading committed files in {repository.name} for the problem and follow-up terms.', 'working')
                        excerpts, receipt = inspect_checkout(repository,
                                                           f"{scope.intent or scope.cluster_label or scope.reason} {question}")
                        code.extend(excerpts)
                        source_note = ' '.join(filter(None, (source_note, receipt)))
                        detail = receipt + (' Selected ' + ', '.join(item['label'] for item in excerpts) + '.' if excerpts else '')
                        record('Finished Git search', detail, 'complete' if excerpts else 'needs_input')
                    else:
                        source_note = ('Select the approved model provider to analyze the pinned GitHub code.' if result.get('github_sources') else
                                       'The selected model provider cannot read the registered Git checkout. Attach relevant code.'
                                       if settings.discovery_repository else 'No Git checkout is connected. Share the service repo or attach the relevant handler or file.')
                        if attachment:
                            source_note = 'Analyzed your attachment. The selected provider has no connected Git source.'
                        if result.get('github_sources'):
                            source_note = ('GitHub candidates are pinned. This model has no permission to read their excerpts.'
                                           if settings.trace_repo_model_provider else
                                           'GitHub candidates are pinned. No model provider is configured to read private code.')
                            record('GitHub references available', source_note, 'complete')
                        else:
                            record('No Git excerpts for this reply', source_note, 'complete' if attachment else 'needs_input')
                if not demo:
                    context_run = {**context_run, 'result': {**context_run['result'],
                                   'warehouse': (result.get('diagnosis') or {}).get('warehouse')}}
                phase = 'Analyzing evidence'
                record(phase, 'Running the local evidence preview.' if demo else
                       f'Using {provider} / {model} to compare available evidence and draft an explanation.', 'working')
                reply = trace_answer(context_run, question.strip(), history, guidance, complete,
                                     code_sources=code, source_note=source_note, related=related)
                reply['related_traces'] = matches
                record('Checked references', f"Validated {len(reply['evidence'])} references in the answer.")
                conversations.finish(turn, reply)
            except InvalidTraceReply as error:
                record('Stopped at reply validation', str(error), 'stopped')
                conversations.finish(turn)
                return self.json_response(502, {'error': str(error)})
            except Exception:
                record(phase, 'This step could not complete. The question and earlier activity were saved.', 'stopped')
                conversations.finish(turn)
                return self.json_response(502, {'error': 'Trace could not complete the answer. Your question is saved.'})
            return self.json_response(200, conversations.recent(employee.id, run_id))

        def trace_events(self, run):
            self.send_response(200)
            self.send_header('Content-Type', 'application/x-ndjson; charset=utf-8')
            self.send_header('Cache-Control', 'no-store, no-transform')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('X-Accel-Buffering', 'no')
            self.send_header('Connection', 'close')
            self.end_headers()
            self.close_connection = True

            def send(kind, data):
                self.wfile.write((json.dumps({'type': kind, 'data': data}) + '\n').encode())
                self.wfile.flush()

            cursor = 0
            deadline = time.monotonic() + 20
            try:
                while True:
                    activity = run.get('activity', [])
                    for step in activity[cursor:]:
                        send('activity', step)
                    cursor = len(activity)
                    if run['status'] in ('succeeded', 'failed'):
                        send('result', self.include_trace_context(run))
                        break
                    send('status', run['status'])
                    if time.monotonic() >= deadline:
                        break
                    time.sleep(0.4)
                    run = store.get(run['id'])
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_request(self, code='-', size='-'):
            self.log_message('%s %s %s', self.command, urlsplit(self.path).path, code)

        def cookie(self, name):
            try:
                cookies = SimpleCookie(self.headers.get('Cookie', ''))
                return cookies[name].value if name in cookies else ''
            except CookieError:
                return ''

        def redirect(self, target, *cookies):
            self.send_response(303)
            self.send_header('Location', target)
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Referrer-Policy', 'no-referrer')
            for name, value, age in cookies:
                secure = '; Secure' if settings.origin.startswith('https://') else ''
                self.send_header('Set-Cookie', f'{name}={value}; Max-Age={age}; Path=/; HttpOnly; SameSite=Lax{secure}')
            self.send_header('Content-Length', '0')
            self.end_headers()

        def employee(self):
            return DEMO_EMPLOYEE if settings.auth_mode == 'demo' else accounts.principal(self.cookie('owe_session'))

        def auth_github(self, route):
            if github_cli:
                return self.redirect('/#settings/connections')
            if not github_accounts:
                return self.redirect('/?github=setup#settings/connections')
            args = parse_qs(route.query)
            principal = self.employee()
            session = self.cookie('owe_session')
            if route.path == '/auth/github':
                destination = args.get('next', ['settings/connections'])[0]
                if not re.fullmatch(r'(?:home|pulse|settings/connections|trace(?:/[a-f0-9]{24})?)', destination):
                    destination = 'settings/connections'
                if not principal:
                    return self.redirect('/auth/login?' + urlencode({'next': destination}))
                return self.redirect(github_accounts.begin(principal.id, session, destination))
            if not principal:
                return self.redirect('/auth/login?next=settings/connections')
            state, code = (args.get(field, [''])[0] for field in ('state', 'code'))
            attempt = github_accounts.consume(state, principal.id, session) if state else None
            if not attempt:
                return self.redirect('/?github=failed#settings/connections')
            verifier, destination = attempt
            if not code or 'error' in args:
                return self.redirect('/?github=cancelled#' + destination)
            try:
                login, grant = github_identity.exchange(code, verifier)
                github_accounts.save(principal.id, login, grant)
            except GitHubSourceError:
                return self.redirect('/?github=failed#' + destination)
            if destination.startswith('trace/'):
                previous = store.get(destination.removeprefix('trace/'))
                if previous and previous['owner_id'] == principal.id and previous['status'] in {'succeeded', 'failed'}:
                    scope = replace(IssueScope(**previous['scope']), github_principal=principal.id)
                    run = service.schedule(scope, principal.id, previous['id'])
                    if run:
                        destination = f"trace/{run['id']}"
            return self.redirect('/?github=connected#' + destination)

        def auth_get(self, route):
            if identity is None:
                return self.json_response(404, {'error': 'Google Workspace sign-in is not enabled.'})
            args = parse_qs(route.query)
            if route.path == '/auth/login':
                destination = args.get('next', [''])[0]
                allowed = r'(?:home(?:/new-trace)?|pulse|profile|settings/(?:profile|keys|connections|access)|trace(?:/[a-f0-9]{24}|\?before=[a-f0-9]{24})?|[a-f0-9]{24})'
                target = f'#{destination}' if re.fullmatch(allowed, destination) else ''
                if self.employee():
                    return self.redirect('/' + target)
                state, nonce, verifier = accounts.begin(target)
                scopes = () if args.get('basic') == ['1'] else data_scopes
                url = identity.login_url(state, nonce, verifier, data_scopes=scopes)
                return self.redirect(url, ('owe_login', state, 600))
            if route.path in {'/auth/google-data', '/auth/bigquery'}:
                if not oauth_sources:
                    return self.json_response(404, {'error': 'Employee Google data connections are not configured.'})
                employee = self.employee()
                if employee is None:
                    return self.redirect('/auth/login?next=settings/connections')
                destination = '@google-data:' + accounts.digest(self.cookie('owe_session'))
                state, nonce, verifier = accounts.begin(destination)
                return self.redirect(identity.data_url(state, nonce, verifier, employee, data_scopes), ('owe_login', state, 600))
            state = args.get('state', [''])[0]
            code = args.get('code', [''])[0]
            if not state or not hmac.compare_digest(state.encode(), self.cookie('owe_login').encode()):
                return self.redirect('/?signin=failed')
            attempt = accounts.consume(state)
            if not attempt:
                return self.redirect('/?signin=failed', ('owe_login', '', 0))
            nonce, verifier, target = attempt
            if target.startswith('@google-data:'):
                employee = self.employee()
                current_target = '@google-data:' + accounts.digest(self.cookie('owe_session'))
                if not employee or not hmac.compare_digest(target, current_target):
                    return self.redirect('/#settings/connections', ('owe_login', '', 0))
                grant = GoogleGrant()
                if code and 'error' not in args:
                    try:
                        consenting, received = identity.exchange_login(code, nonce, verifier)
                        if consenting.id == employee.id:
                            grant = received
                    except (ValueError, OSError, KeyError):
                        pass
                schedule_google_checks(employee, grant)
                return self.redirect('/#settings/connections', ('owe_login', '', 0))
            if not code or 'error' in args:
                return self.redirect('/?signin=failed' + target, ('owe_login', '', 0))
            try:
                principal, grant = identity.exchange_login(code, nonce, verifier)
            except Exception as error:
                self.log_message('Google OAuth exchange failed (%s).', type(error).__name__)
                return self.redirect('/?signin=failed' + target, ('owe_login', '', 0))
            schedule_google_checks(principal, grant)
            accounts.end(self.cookie('owe_session'))
            session = accounts.session(principal, settings.session_ttl)
            destination = '/' + target
            if github_accounts and not github_cli and not github_allowed(principal):
                destination = '/auth/github?' + urlencode({'next': target.removeprefix('#') or 'home'})
            return self.redirect(destination, ('owe_login', '', 0), ('owe_session', session, settings.session_ttl))

        def do_GET(self):
            route = urlsplit(self.path)
            if route.path in {'/auth/github', '/auth/github/callback'}:
                return self.auth_github(route)
            if route.path in {'/auth/login', settings.google_callback_path, '/auth/google-data', '/auth/bigquery'}:
                return self.auth_get(route)
            if route.path in ASSETS:
                name, content_type = ASSETS[route.path]
                return self.respond(200, (STATIC / name).read_bytes(), content_type)
            employee = self.employee()
            if route.path == '/api/session':
                return self.json_response(200, {'signed_in': employee is not None,
                                                'name': employee.display_name if employee else None,
                                                'given_name': (employee.given_name or None) if employee else None,
                                                'email': (employee.email or None) if employee else None,
                                                'auth_mode': settings.auth_mode,
                                                'model_connected': bool(employee and profile(employee)['connected'])})
            if not employee:
                return self.json_response(401, {'error': 'Sign in to OWE.'})
            if route.path == '/api/settings':
                checks = {name: accounts.connection_check(employee.id, source.binding) or ''
                          for name, source in oauth_sources.items()}
                if managed_bigquery:
                    binding = bigquery.binding
                    check = accounts.connection_check(managed_check_id, binding)
                    if check is None:
                        if accounts.begin_managed_check(managed_check_id, binding):
                            connection_worker.submit(finish_connection_check, managed_check_id, bigquery, binding, '')
                        check = accounts.connection_check(managed_check_id, binding)
                    checks['bigquery'] = check or ''
                return self.json_response(200, settings_catalog(demo=demo, local_checkout=bool(settings.discovery_repository), github_connected=github_allowed(employee),
                                                                github_configured=bool(github_accounts and not github_cli), github_cli=cli_operator(employee),
                                                                google_status=checks, managed_bigquery=managed_bigquery))
            if route.path == '/api/agent-access':
                return self.json_response(200, profile(employee))
            if route.path == '/api/trace/source-status':
                return self.json_response(200, {'repository': settings.discovery_repository.name if settings.discovery_repository else None,
                                                'provider': settings.trace_repo_model_provider,
                                                'github': github_allowed(employee), 'github_configured': bool(github_accounts and not github_cli)})
            if route.path == '/api/skills':
                return self.json_response(200, skills.inventory())
            if route.path.startswith('/api/skills/'):
                reference = skills.reference(route.path.removeprefix('/api/skills/'))
                if reference is None:
                    return self.json_response(404, {'error': 'Skill not found.'})
                return self.json_response(200, reference)
            if route.path.startswith('/api/pulse/updates/'):
                job = snapshots.update(route.path.rsplit('/', 1)[-1], employee.id)
                if job:
                    return self.json_response(200, job)
                return self.json_response(404, {'error': 'Update not found.'})
            if route.path == '/api/pulse/ownership':
                return self.json_response(200, ownership.list_for(employee.id))
            if route.path == '/api/pulse':
                lob = parse_qs(route.query).get('lob', ['Motor'])[0]
                if lob not in portfolios:
                    return self.json_response(400, {'error': 'Unknown portfolio.'})
                return self.json_response(200, pulse(lob))
            if route.path == '/api/investigations':
                before_id = parse_qs(route.query).get('before', [None])[0]
                before = None
                if before_id:
                    previous = store.get(before_id)
                    if not previous or previous['owner_id'] != employee.id:
                        return self.json_response(404, {'error': 'History entry not found.'})
                    before = (previous['created_at'], previous['id'])
                return self.json_response(200, store.recent(employee.id, before))
            if route.path.startswith('/api/investigations/'):
                record = store.get(route.path.rsplit('/', 1)[-1])
                if record and record.get('owner_id') == employee.id:
                    if self.headers.get('Accept') == 'application/x-ndjson':
                        return self.trace_events(record)
                    record = self.include_trace_context(record)
                    if parse_qs(route.query).get('format') == ['journey-review']:
                        review = (record.get('result') or {}).get('product_journey')
                        if review is None:
                            return self.json_response(404, {'error': 'Journey review not available for this Trace.'})
                        return self.json_response(200, review)
                    return self.json_response(200, record)
            if route.path.startswith('/api/trace/conversation/'):
                record = store.get(route.path.rsplit('/', 1)[-1])
                if record and record['owner_id'] == employee.id:
                    latest = parse_qs(route.query).get('latest') == ['1']
                    return self.json_response(200, conversations.recent(employee.id, record['id'], limit=1 if latest else 100))
            return self.json_response(404, {'error': 'Not found.'})

        def do_POST(self):
            employee = self.employee()
            if not employee:
                return self.json_response(401, {'error': 'Sign in to OWE.'})
            origin = self.headers.get('Origin')
            if (origin or settings.auth_mode == 'google') and origin != settings.origin:
                return self.json_response(403, {'error': 'Invalid request origin.'})
            if self.path == '/auth/logout':
                accounts.end(self.cookie('owe_session'))
                return self.redirect('/?signin=signed-out', ('owe_session', '', 0))
            if self.path not in {'/api/investigations', '/api/discovery', '/api/discovery/review', '/api/discovery/ownership', '/api/pulse/refresh', '/api/pulse/ownership', '/api/agent-access',
                                 '/api/agent-access/remove', '/api/agent-access/model', '/api/trace/conversation'}:
                return self.json_response(404, {'error': 'Not found.'})
            if self.headers.get('Content-Type') != 'application/json':
                return self.json_response(415, {'error': 'Expected application/json.'})
            try:
                length = int(self.headers.get('Content-Length', 0))
                if not 0 < length <= (170000 if self.path == '/api/trace/conversation' else 8192 if self.path == '/api/discovery' else 2048):
                    raise ValueError
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict):
                    raise ValueError
            except (ValueError, UnicodeError):
                return self.json_response(400, {'error': 'Invalid request.'})
            if self.path == '/api/trace/conversation':
                return self.trace_conversation(employee, data)
            if self.path.startswith('/api/agent-access'):
                current = profile(employee)
                if demo:
                    if self.path == '/api/agent-access' and data.get('demo') is True:
                        return self.json_response(200, current)
                    return self.json_response(403, {'error': 'The local demo uses its built-in classifier.'})
                if access is None:
                    return self.json_response(403, {'error': 'Model providers are disabled for this deployment.'})
                provider = data.get('provider', current['provider'] if self.path.endswith('/model') else 'bifrost')
                if not isinstance(provider, str) or provider not in current['providers']:
                    return self.json_response(400, {'error': 'This provider is disabled by workspace policy.'})
                if self.path.endswith('/remove'):
                    accounts.remove_credential(employee.id, provider)
                    return self.json_response(200, profile(employee))
                if self.path.endswith('/model'):
                    try:
                        selection = access.validate_selection(employee, provider, data.get('model'))
                    except ValueError as error:
                        return self.json_response(400, {'error': str(error)})
                    accounts.prefer_model(employee.id, selection.model, selection.provider)
                    return self.json_response(200, profile(employee))
                try:
                    return self.json_response(200, access.connect(employee, data.get('key'), provider))
                except ValueError as error:
                    return self.json_response(400, {'error': str(error)})
            if self.path == '/api/discovery':
                intent = data.get('intent')
                if not isinstance(intent, str) or not 12 <= len(intent.strip()) <= 1200:
                    return self.json_response(400, {'error': 'Describe the customer problem in 12 to 1,200 characters.'})
                hints = {}
                for field in ('repository_hint', 'api_hint', 'event_hint'):
                    value = data.get(field, '')
                    if not isinstance(value, str) or len(value.strip()) > 180:
                        return self.json_response(400, {'error': 'Use up to 180 characters for each source hint.'})
                    hints[field] = value.strip()
                previous = None
                if 'from_run' in data:
                    run_id = data['from_run']
                    previous = store.get(run_id) if isinstance(run_id, str) else None
                    if not previous or previous['owner_id'] != employee.id:
                        return self.json_response(404, {'error': 'Discovery not found.'})
                if previous and intent.strip() == (previous['scope']['intent'] or previous['scope']['reason']):
                    existing = IssueScope(**previous['scope'])
                    return self.discover(replace(existing, **hints), employee, previous['id'])
                issue_id = (match_api(hints['api_hint']) or match_intent(intent)) if settings.discovery_repository is None else None
                issue = next((item for item in ISSUES if item['id'] == issue_id), None)
                scope = scope_intent(intent.strip(), SOURCE_VERSION, TAXONOMY_VERSION, issue)
                return self.discover(replace(scope, **hints), employee, previous['id'] if previous else None)
            if self.path == '/api/discovery/review':
                run_id, verdict, note = data.get('id'), data.get('verdict'), data.get('note', '')
                if not isinstance(run_id, str) or verdict not in ('confirmed', 'needs_correction') or not isinstance(note, str) or len(note) > 320:
                    return self.json_response(400, {'error': 'Choose a review verdict and use up to 320 characters for the note.'})
                run = store.get(run_id)
                if not run or run['owner_id'] != employee.id:
                    return self.json_response(404, {'error': 'Discovery not found.'})
                if not run.get('result') or not run['result']['stages']:
                    return self.json_response(409, {'error': 'Connect evidence before reviewing a customer path.'})
                return self.json_response(200, store.review(run_id, verdict, note.strip()))
            if self.path == '/api/discovery/ownership':
                run_id = data.get('id')
                run = store.get(run_id) if isinstance(run_id, str) else None
                if not run or run['owner_id'] != employee.id:
                    return self.json_response(404, {'error': 'Discovery not found.'})
                fields = draft_fields(data)
                if not fields:
                    return self.json_response(400, {'error': 'Enter a customer outcome and its success proof within the field limits.'})
                issue_id, path = ownership_scope(run)
                scope = run['scope']
                draft = ownership.save(employee.id, {
                    **fields, 'issue_id': issue_id, 'path': path, 'level': len(path) + 1,
                    'owner_name': employee.display_name, 'label': scope.get('cluster_label') or scope['reason'],
                    'lob': scope['lob'], 'snapshot': scope.get('snapshot_at'), 'taxonomy_version': scope['taxonomy_version'],
                    'trace_run_id': run_id, 'git_revision': (run.get('result') or {}).get('git_revision'),
                })
                return self.json_response(200, draft)
            if self.path == '/api/pulse/refresh':
                lob = data.get('lob')
                if not isinstance(lob, str) or lob not in portfolios or not portfolios[lob]['connected']:
                    return self.json_response(400, {'error': 'Choose a portfolio with a connected source.'})
                current = profile(employee)
                model, provider = current['selected_model'], current['provider']
                if not model and lob in {'All', 'Motor'}:
                    if access is None:
                        return self.json_response(403, {'error': 'Model-based Pulse updates are disabled for this deployment.'})
                    return self.json_response(403, {'code': 'model_key_required', 'error': 'Add an API key to refresh this Pulse snapshot.'})
                try:
                    job_id = updates.schedule(snapshot_key(lob), employee.id, model or 'none', CLASSIFIER_VERSION,
                                              lambda: with_portfolio(build_snapshot(lob, employee, model, provider), lob))
                except sqlite3.Error:
                    return self.json_response(503, {'error': 'Could not start an update. The previous snapshot is still saved.'})
                if job_id is None:
                    return self.json_response(409, {'error': 'An update for this portfolio is already running.'})
                return self.json_response(202, {'id': job_id, 'status': 'queued'})
            issue_id = data.get('issue_id')
            if self.path == '/api/pulse/ownership' or 'path' in data:
                selection = selected_node(data)
                if selection is None:
                    return self.json_response(409, {'error': 'This group could not be found in the saved snapshot. Refresh Pulse before trying again.'})
                issue, node = selection
                if self.path == '/api/pulse/ownership':
                    fields = draft_fields(data)
                    if not fields:
                        return self.json_response(400, {'error': 'Enter a customer outcome and its success proof within the field limits.'})
                    draft = ownership.save(employee.id, {
                        **fields, 'owner_name': employee.display_name, 'issue_id': issue_id, 'path': node['path'],
                        'level': node['level'], 'label': node.get('label', issue['reason']), 'lob': issue['lob'],
                        'snapshot': data['snapshot'], 'taxonomy_version': TAXONOMY_VERSION,
                    })
                    return self.json_response(200, draft)
                scope = IssueScope(
                    id=issue_id, lob=issue['lob'], journey=issue['journey'], reason=issue['reason'],
                    start=START, end=END, source_version=SOURCE_VERSION, taxonomy_version=TAXONOMY_VERSION,
                    cluster_path=tuple(node['path']), cluster_label=node.get('label'),
                    sample_case_ids=tuple(node['sample_case_ids']),
                    snapshot_at=data['snapshot'], ticket_count=node['tickets'],
                    draft_suggestion=node.get('draft_suggestion'),
                )
                return self.discover(scope, employee)
            issue = next((item for item in ISSUES if item['id'] == issue_id), None)
            if issue is None:
                return self.json_response(400, {'error': 'Select a problem from Pulse.'})
            scope = IssueScope(**issue, start=START, end=END, source_version=SOURCE_VERSION, taxonomy_version=TAXONOMY_VERSION)
            return self.discover(scope, employee)

    return Handler


def main():
    parser = argparse.ArgumentParser(description='Run the OWE workspace.')
    local_env = Path('.env')
    parser.add_argument('--env-file', type=Path, default=local_env if local_env.is_file() else None)
    args = parser.parse_args()
    try:
        settings = load_settings(args.env_file)
        handler = make_handler(InvestigationStore(settings.database), settings)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    with ThreadingHTTPServer((settings.host, settings.port), handler) as server:
        identity_mode = 'Google Workspace SSO' if settings.auth_mode == 'google' else 'local demo'
        print(f'OWE at {settings.origin} ({identity_mode})', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            handler.close_trace_worker()


if __name__ == '__main__':
    main()
