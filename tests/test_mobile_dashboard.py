from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from flask import Flask, make_response

from routes.ui import projects
from services.mobile_ui import greeting_name, mobile_url
from services.workspace_embed_service import WORKSPACE_LV, build_workspace_embed_result


class MobileDashboardTests(TestCase):
    def setUp(self):
        root = Path(__file__).resolve().parents[1]
        self.app = Flask(__name__, template_folder=str(root / "templates"))
        self.user = {"id": 7, "user_id": 7, "display_name": "Tobias <Test>",
                     "authenticated": True, "persistent": True, "demo_mode": False}
        auth_context = patch.object(projects, '_platform_auth_context', return_value=None)
        auth_context.start()
        self.addCleanup(auth_context.stop)

    def test_greeting_prefers_profile_name_without_guessing_from_email(self):
        self.assertEqual(greeting_name({'display_name': 'name@example.org'}, {'first_name': 'Tobias'}), 'Tobias')
        self.assertEqual(greeting_name({'display_name': 'name@example.org'}), '')
        self.assertEqual(greeting_name({'display_name': 'Ada Lovelace'}), 'Ada Lovelace')

    def test_mobile_home_is_personal_no_store_and_does_not_construct_workspaces(self):
        for view in [projects.project_root, projects.projects_list_page]:
            with self.subTest(view=view.__name__), self.app.test_request_context('/?allow_embed=1&client_source=mobile'), \
                    patch.object(projects, '_current_user_payload', return_value=self.user), \
                    patch.object(projects, '_render_project_shell') as shell, \
                    patch.object(projects, '_current_project_identifier_from_request') as selected:
                response = view()
                html = response.get_data(as_text=True)
                self.assertEqual(response.status_code, 200)
                self.assertIn('Hallo Tobias &lt;Test&gt;', html)
                self.assertIn('Neues Projekt anlegen', html)
                self.assertIn('no-store', response.headers['Cache-Control'])
                self.assertNotIn('<iframe', html)
                self.assertNotIn('js/chat/main.js', html)
                shell.assert_not_called()
                selected.assert_not_called()

    def test_desktop_home_keeps_the_existing_shell(self):
        with self.app.test_request_context('/'), \
                patch.object(projects, '_current_user_payload', return_value=self.user), \
                patch.object(projects, '_current_project_identifier_from_request', return_value=''), \
                patch.object(projects, '_render_project_shell', return_value='desktop') as shell:
            self.assertEqual(projects.project_root(), 'desktop')
            shell.assert_called_once_with(selected_project=None, is_new=True)

    def test_project_selection_opens_map_on_desktop_and_mobile(self):
        project = object()
        for query in ('', '?allow_embed=1&client_source=mobile'):
            with self.subTest(query=query), self.app.test_request_context('/project=prj_test' + query), \
                    patch.object(projects, '_current_user_payload', return_value=self.user), \
                    patch.object(projects, '_load_selected_project', return_value=project), \
                    patch.object(projects, '_render_project_shell', return_value='map') as shell:
                self.assertEqual(projects.project_by_equals('prj_test'), 'map')
                shell.assert_called_once_with(selected_project=project, is_new=False, initial_workspace='map')

    def test_explicit_workspace_links_keep_the_requested_workspace(self):
        project = object()
        with self.app.test_request_context('/project=prj_test/3d'), \
                patch.object(projects, '_current_user_payload', return_value=self.user), \
                patch.object(projects, '_load_selected_project', return_value=project), \
                patch.object(projects, '_render_project_shell', return_value='3d') as shell:
            self.assertEqual(projects.project_workspace_by_equals('prj_test', '3d'), '3d')
            shell.assert_called_once_with(selected_project=project, is_new=False, initial_workspace='3d')

    def test_mobile_marker_does_not_bypass_blocked_or_unavailable_auth(self):
        for status in (403, 503):
            with self.subTest(status=status), self.app.test_request_context('/?client_source=mobile'), \
                    patch.object(projects, '_current_user_payload', return_value=self.user), \
                    patch.object(projects, '_is_access_blocked_context', return_value=True), \
                    patch.object(projects, '_blocked_response', return_value=make_response('blocked', status)), \
                    patch.object(projects, '_render_mobile_dashboard') as dashboard:
                self.assertEqual(projects.project_root().status_code, status)
                dashboard.assert_not_called()

    def test_mobile_project_shell_has_a_home_link_without_a_second_project_list(self):
        with self.app.test_request_context('/project=new?allow_embed=1&client_source=mobile'), \
                patch.object(projects, '_current_user_payload', return_value=self.user), \
                patch.object(projects, '_ensure_project_conversation', return_value=None), \
                patch.object(projects, '_project_payload_for_template', return_value={'public_id': 'new'}), \
                patch.object(projects, '_notice_stream_context', return_value={'enabled': False}), \
                patch.object(projects, '_project_sidebar_context') as sidebar:
            response = projects._render_project_shell(selected_project=None, is_new=True)
            html = response.get_data(as_text=True)
            self.assertEqual(response.status_code, 200)
            self.assertIn('aria-label="Zur Startseite"', html)
            self.assertIn('href="/?allow_embed=1&amp;client_source=mobile"', html)
            self.assertNotIn('data-vp-project-sidebar', html)
            self.assertNotIn('js/chat/project_sidebar', html)
            sidebar.assert_not_called()

    def test_mobile_initial_iframe_paths_carry_context_but_api_paths_stay_unchanged(self):
        with self.app.test_request_context('/project=new?allow_embed=1&client_source=mobile'):
            context = projects._workspace_context_for_project(
                project=None, project_payload={}, conversation=None, current_user=self.user, is_new=True)
            self.assertEqual(context['paths']['apiPath'], '/v1/projects')
            self.assertEqual(parse_qs(urlsplit(context['project_url']).query)['client_source'], ['mobile'])
            self.assertEqual(context['editor_url'], '')

    def test_mobile_embed_marker_cannot_forward_untrusted_identity_or_tokens(self):
        result = build_workspace_embed_result(
            WORKSPACE_LV,
            project_payload={'public_id': 'prj_mobile', 'access': {'role': 'viewer', 'can_view': True}},
            current_user={'authenticated': True},
            extra_params={'allow_embed': '1', 'client_source': 'mobile', 'role': 'owner', 'token': 'secret'})
        self.assertTrue(result.ok)
        self.assertEqual(result.params, {'project_public_id': 'prj_mobile', 'allow_embed': '1', 'client_source': 'mobile'})

    def test_mobile_urls_preserve_existing_query_and_fragment(self):
        target = urlsplit(mobile_url('/project=new?lang=de#details'))
        self.assertEqual(target.fragment, 'details')
        self.assertEqual(parse_qs(target.query), {'lang': ['de'], 'allow_embed': ['1'], 'client_source': ['mobile']})
        self.assertEqual(mobile_url(''), '')
        self.assertEqual(mobile_url('https://example.org/'), 'https://example.org/')
        self.assertEqual(mobile_url('//example.org/'), '//example.org/')
