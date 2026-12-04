from importlib import resources


def test_package_contains_templates_static_and_migrations():
    root = resources.files('trace_lens')
    assert root.joinpath('templates/base.html').is_file()
    assert root.joinpath('static/app.css').is_file()
    assert root.joinpath('migrations/env.py').is_file()
    assert root.joinpath('migrations/versions/0001_workspace.py').is_file()
