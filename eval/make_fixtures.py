"""Generate the reconstructed form fixtures in eval/fixtures/.

  python eval/make_fixtures.py

These forms require signing in, or are rendered by JavaScript, so they can't be saved directly. Each one is
rebuilt from the field labels, helper text, and options of the live form, and marked RECONSTRUCTED at the top.
Existing fixtures that aren't listed here (saved copies and earlier reconstructions) are left untouched.

Spec items:
  ("h", text)                                   section heading
  ("text", name, label, help, placeholder)      text input (help and placeholder may be "")
  ("area", name, label, help)                   textarea
  ("select", name, label, help, [options])      select
  ("radio", name, legend, [options])            radio group in a fieldset
  ("check", name, label, help)                  checkbox
"""
from html import escape
from pathlib import Path

HERE = Path(__file__).parent / "fixtures"


def render(source, title, heading, intro, items):
    out = [f"<!-- RECONSTRUCTED fixture: mirrors {source} (login required or rendered by JavaScript). -->",
           f"<html><head><title>{escape(title)}</title></head><body><main>",
           f"<h1>{escape(heading)}</h1>", f"<p>{escape(intro)}</p>", "<form>"]
    n = 0
    for it in items:
        kind = it[0]
        if kind == "h":
            out.append(f"<h2>{escape(it[1])}</h2>")
            continue
        n += 1
        fid = f"f{n}"
        if kind in ("text", "area", "select", "check"):
            name, label, help_ = it[1], it[2], it[3]
            desc = f' aria-describedby="{fid}-help"' if help_ else ""
            if kind == "text":
                ph = f' placeholder="{escape(it[4])}"' if len(it) > 4 and it[4] else ""
                out.append(f'<label for="{fid}">{escape(label)}</label>'
                           f'<input id="{fid}" name="{escape(name)}" type="text"{ph}{desc}>')
            elif kind == "area":
                out.append(f'<label for="{fid}">{escape(label)}</label>'
                           f'<textarea id="{fid}" name="{escape(name)}"{desc}></textarea>')
            elif kind == "select":
                opts = "".join(f"<option>{escape(o)}</option>" for o in it[4])
                out.append(f'<label for="{fid}">{escape(label)}</label>'
                           f'<select id="{fid}" name="{escape(name)}"{desc}>{opts}</select>')
            else:
                out.append(f'<label><input type="checkbox" id="{fid}" name="{escape(name)}"{desc}> {escape(label)}</label>')
            if help_:
                out.append(f'<p id="{fid}-help">{escape(help_)}</p>')
        elif kind == "radio":
            name, legend, opts = it[1], it[2], it[3]
            radios = "\n".join(f'<label><input type="radio" name="{escape(name)}" value="{i}"> {escape(o)}</label>'
                               for i, o in enumerate(opts))
            out.append(f"<fieldset><legend>{escape(legend)}</legend>\n{radios}</fieldset>")
    out.append("</form></main></body></html>")
    return "\n".join(out) + "\n"


FORMS = {
    # ------------------------------------------------------------------ npm
    "npm/sign_up": ("https://www.npmjs.com/signup", "Sign up | npm", "Sign Up", "Create your npm account.", [
        ("text", "username", "Username", "", ""),
        ("text", "email", "Email address", "", ""),
        ("text", "password", "Password", "", ""),
        ("check", "eula", "I agree to the End User License Agreement and the Privacy Policy.", ""),
    ]),
    "npm/new_token": ("https://www.npmjs.com/settings/~/tokens/granular-access-tokens/new",
                      "Generate New Token | npm", "Generate new token", "Granular access token", [
        ("text", "tokenName", "Token name", "", ""),
        ("area", "tokenDescription", "Description", ""),
        ("check", "bypass2fa", "Bypass two-factor authentication",
         "Allow this token to perform write actions without two-factor authentication."),
        ("select", "expirationDays", "Expiration", "", ["7 days", "30 days", "60 days", "90 days", "Custom..."]),
        ("text", "allowedIpRanges", "Allowed IP ranges", "", "e.g. 192.168.1.1/32"),
        ("h", "Packages and scopes"),
        ("select", "packagesPermission", "Permissions", "", ["No access", "Read-only", "Read and write"]),
        ("radio", "selectedPackagesAndScopes", "Select packages",
         ["All packages", "Only select packages and scopes"]),
        ("h", "Organizations"),
        ("select", "orgsPermission", "Organization permissions", "", ["No access", "Read-only", "Read and write"]),
    ]),
    "npm/new_org": ("https://www.npmjs.com/org/create", "Create an Organization | npm",
                    "Create an Organization", "Organizations let teams share packages and manage access.", [
        ("text", "orgName", "Name", "Your organization name is also your scope, e.g. @my-org.", ""),
        ("radio", "plan", "Plan", ["Unlimited public packages (Free)", "Unlimited private packages ($7 per user/month)"]),
        ("h", "Invite members"),
        ("text", "inviteUser", "Username or email", "", ""),
        ("select", "inviteRole", "Role", "", ["Member", "Admin", "Owner"]),
    ]),
    "npm/package_access": ("https://www.npmjs.com/package/~/access", "Package settings | npm",
                           "Package settings", "Manage access to this package.", [
        ("h", "Publishing access"),
        ("radio", "publishRequires2fa", "Publishing access", [
            "Don't require two-factor authentication",
            "Require two-factor authentication or a granular access token with bypass 2fa enabled",
            "Require two-factor authentication and disallow tokens"]),
        ("h", "Maintainers"),
        ("text", "maintainer", "Invite maintainer", "Username of the npm user to add.", ""),
        ("h", "Deprecate package"),
        ("area", "deprecationMessage", "Deprecation message", "Shown to users when they install the package."),
    ]),
    "npm/account": ("https://www.npmjs.com/settings/~/profile", "Account settings | npm", "Account",
                    "Manage your npm account.", [
        ("text", "fullname", "Full Name", "", ""),
        ("text", "email", "Email", "", ""),
        ("h", "Two-Factor Authentication"),
        ("radio", "tfaMode", "Two-factor authentication mode", ["Authorization and writes", "Authorization only"]),
    ]),
    # ------------------------------------------------------------------ Docker Hub
    "dockerhub/sign_up": ("https://app.docker.com/signup", "Sign up | Docker", "Create your account",
                          "Sign up for a Docker account.", [
        ("text", "email", "Email", "", ""),
        ("text", "username", "Username", "", ""),
        ("text", "password", "Password", "", ""),
        ("check", "marketing", "Send me occasional product updates and announcements.", ""),
    ]),
    "dockerhub/new_repository": ("https://hub.docker.com/repository/create", "Create repository | Docker Hub",
                                 "Create repository", "Store and share container images.", [
        ("select", "namespace", "Namespace", "", ["my-user", "my-org"]),
        ("text", "name", "Repository Name", "", ""),
        ("area", "description", "Short description", ""),
        ("radio", "visibility", "Visibility", ["Public", "Private"]),
    ]),
    "dockerhub/new_token": ("https://app.docker.com/settings/personal-access-tokens/create",
                            "Create access token | Docker", "Create access token",
                            "Use a personal access token instead of your password to sign in from the Docker CLI.", [
        ("text", "description", "Access token description", "", ""),
        ("select", "expiration", "Expiration date", "", ["None", "30 days", "60 days", "90 days", "Custom"]),
        ("select", "scopes", "Access permissions", "",
         ["Read, Write, Delete", "Read & Write", "Read-only", "Public Repo Read-only"]),
    ]),
    "dockerhub/repository_settings": ("https://hub.docker.com/repository/docker/~/settings",
                                      "Repository settings | Docker Hub", "Settings", "Repository settings.", [
        ("h", "Visibility settings"),
        ("radio", "visibility", "Visibility settings", ["Public", "Private"]),
        ("h", "Immutable tags"),
        ("check", "immutableTags", "Immutable tags", "Prevent image tags from being overwritten after they're pushed."),
        ("text", "immutableTagRules", "Tag rules", "Regular expressions for tags that can't be overwritten.", ""),
        ("h", "Delete repository"),
        ("text", "confirmName", "Repository name", "Type the repository name to confirm deletion.", ""),
    ]),
    "dockerhub/default_privacy": ("https://hub.docker.com/settings/general", "Settings | Docker Hub",
                                  "Repository settings", "Default settings for new repositories.", [
        ("radio", "defaultPrivacy", "Default repository privacy", ["Public", "Private"]),
        ("check", "autoDelete", "Delete images that haven't been pulled recently", ""),
    ]),
    "dockerhub/new_org": ("https://app.docker.com/admin/create-org", "Create organization | Docker",
                          "Create an organization", "Organizations let teams share repositories and manage members.", [
        ("text", "orgNamespace", "Organization namespace", "", ""),
        ("text", "companyName", "Company name", "", ""),
        ("h", "Invite members"),
        ("text", "invitee", "Docker ID or email", "", ""),
        ("select", "role", "Role", "", ["Member", "Editor", "Owner"]),
        ("select", "team", "Team", "", ["None"]),
    ]),
    # ------------------------------------------------------------------ Hugging Face
    "huggingface/join": ("https://huggingface.co/join", "Join Hugging Face", "Join Hugging Face",
                         "Join the community of machine learners!", [
        ("text", "email", "Email Address", "", ""),
        ("text", "password", "Password", "", ""),
        ("h", "Complete your profile"),
        ("text", "username", "Username", "", ""),
        ("text", "fullname", "Full name", "", ""),
        ("text", "github", "GitHub username", "", ""),
        ("text", "homepage", "Homepage", "", ""),
        ("text", "interests", "AI & ML interests", "", ""),
        ("check", "terms", "I have read and agree with the Terms of Service and the Code of Conduct", ""),
    ]),
    "huggingface/new_model": ("https://huggingface.co/new", "New model | Hugging Face",
                              "Create a new model repository",
                              "A repository contains all model files, including the revision history.", [
        ("select", "owner", "Owner", "", ["my-user", "my-org"]),
        ("text", "name", "Model name", "", ""),
        ("select", "license", "License", "", ["apache-2.0", "mit", "openrail", "cc-by-4.0", "other"]),
        ("radio", "private", "Visibility", [
            "Public: Anyone on the internet can see this model. Only you (personal model) or members of your organization (organization model) can commit.",
            "Private: Only you (personal model) or members of your organization (organization model) can see and commit to this model."]),
    ]),
    "huggingface/new_dataset": ("https://huggingface.co/new-dataset", "New dataset | Hugging Face",
                                "Create a new dataset repository",
                                "A repository contains all dataset files, including the revision history.", [
        ("select", "owner", "Owner", "", ["my-user", "my-org"]),
        ("text", "name", "Dataset name", "", ""),
        ("select", "license", "License", "", ["apache-2.0", "mit", "cc-by-4.0", "cc0-1.0", "other"]),
        ("radio", "private", "Visibility", ["Public", "Private"]),
    ]),
    "huggingface/new_space": ("https://huggingface.co/new-space", "New Space | Hugging Face",
                              "Create a new Space",
                              "Spaces are Git repositories that host application code for machine learning demos.", [
        ("select", "owner", "Owner", "", ["my-user", "my-org"]),
        ("text", "name", "Space name", "", ""),
        ("text", "description", "Short description", "", ""),
        ("select", "license", "License", "", ["apache-2.0", "mit", "other"]),
        ("radio", "sdk", "Select the Space SDK", ["Gradio", "Docker", "Static"]),
        ("select", "hardware", "Space hardware", "", ["CPU basic · 2 vCPU · 16 GB · FREE", "CPU upgrade", "Nvidia T4 small", "ZeroGPU"]),
        ("radio", "private", "Visibility", ["Public", "Private"]),
    ]),
    "huggingface/new_token": ("https://huggingface.co/settings/tokens/new", "Access Tokens | Hugging Face",
                              "Create new Access Token", "Access tokens authenticate your identity to the Hugging Face Hub.", [
        ("radio", "tokenType", "Token type", ["Fine-grained", "Read", "Write"]),
        ("text", "displayName", "Token name", "", ""),
        ("h", "Repositories"),
        ("check", "repoRead", "Read access to contents of all repos under your personal namespace", ""),
        ("check", "repoWrite", "Write access to contents/settings of all repos under your personal namespace", ""),
        ("h", "Inference"),
        ("check", "inferenceProviders", "Make calls to Inference Providers", ""),
        ("h", "Webhooks"),
        ("check", "webhooks", "Access webhooks", ""),
    ]),
    "huggingface/repo_settings": ("https://huggingface.co/~/settings", "Settings | Hugging Face",
                                  "Repository settings", "Settings for this model repository.", [
        ("h", "Gated access"),
        ("check", "gated", "Enable access requests",
         "Users must share their contact information and accept your conditions before accessing the files."),
        ("select", "gatedMode", "Approval mode", "", ["Automatic approval", "Manual approval"]),
        ("h", "Rename or transfer this model"),
        ("text", "newName", "New name", "", ""),
        ("h", "Delete this model"),
        ("text", "confirmDelete", "Model name", "Type the full model name to confirm.", ""),
    ]),
    # ------------------------------------------------------------------ Read the Docs
    "readthedocs/import_project": ("https://app.readthedocs.org/dashboard/import/manual/",
                                   "Import project | Read the Docs", "Import a project manually",
                                   "Configure a project that isn't connected to your Git provider.", [
        ("text", "name", "Name", "", ""),
        ("text", "repo", "Repository URL", "Repository URL that points to the root of your repository.", ""),
        ("text", "default_branch", "Default branch",
         "What branch \"latest\" points to. Leave empty to use the default value for your VCS.", ""),
        ("select", "language", "Language", "", ["English", "Spanish", "German", "Japanese"]),
    ]),
    "readthedocs/project_settings": ("https://app.readthedocs.org/dashboard/~/edit/",
                                     "Project settings | Read the Docs", "Settings", "Project settings.", [
        ("text", "name", "Name", "", ""),
        ("text", "repo", "Repository URL", "", ""),
        ("area", "description", "Description", ""),
        ("text", "project_url", "Project homepage", "", ""),
        ("select", "programming_language", "Programming language", "", ["Python", "JavaScript", "Other"]),
        ("select", "default_version", "Default version", "The version of your project that / redirects to.", ["latest", "stable"]),
        ("text", "default_branch", "Default branch", "", ""),
        ("text", "readthedocs_yaml_path", "Path for .readthedocs.yaml",
         "The path to your .readthedocs.yaml file from the root of your repository.", ""),
        ("select", "versioning_scheme", "URL versioning scheme", "", [
            "Multiple versions with translations (/<language>/<version>/<filename>)",
            "Multiple versions without translations (/<version>/<filename>)",
            "Single version without translations (/<filename>)"]),
        ("check", "external_builds_enabled", "Build pull requests for this project", ""),
        ("check", "show_version_warning", "Show version warning", ""),
    ]),
    "readthedocs/environment_variable": ("https://app.readthedocs.org/dashboard/~/environmentvariables/create/",
                                         "Environment variables | Read the Docs", "Add environment variable",
                                         "Environment variables are available during the build.", [
        ("text", "name", "Name", "", ""),
        ("text", "value", "Value", "", ""),
        ("check", "public", "Public",
         "Expose this environment variable in pull request builds, where it may be visible to others."),
    ]),
    "readthedocs/automation_rule": ("https://app.readthedocs.org/dashboard/~/rules/regex/create/",
                                    "Automation rules | Read the Docs", "Add automation rule",
                                    "Automation rules act on versions as they are created.", [
        ("text", "description", "Description", "", ""),
        ("select", "predefined_match_arg", "Match", "", ["Any version", "SemVer versions", "Custom match"]),
        ("text", "match_arg", "Custom match", "A regular expression to match the version.", ""),
        ("select", "version_type", "Version type", "", ["Tag", "Branch"]),
        ("select", "action", "Action", "", ["Activate version", "Hide version", "Make version public",
                                            "Make version private", "Set version as default", "Delete version"]),
    ]),
    "readthedocs/redirect": ("https://app.readthedocs.org/dashboard/~/redirects/create/",
                             "Redirects | Read the Docs", "Add redirect", "Redirects send readers from one URL to another.", [
        ("select", "redirect_type", "Redirect type", "", ["Page redirect", "Exact redirect",
                                                         "Clean URL to HTML", "HTML to clean URL"]),
        ("text", "from_url", "From URL", "", ""),
        ("text", "to_url", "To URL", "", ""),
        ("select", "http_status", "HTTP status", "", ["301 - Permanent redirect", "302 - Temporary redirect"]),
        ("check", "force", "Force redirect", "Apply the redirect even if the page exists."),
        ("check", "enabled", "Enabled", ""),
    ]),
    # ------------------------------------------------------------------ more forms for existing sites
    "github/ssh_key": ("https://github.com/settings/ssh/new", "Add new SSH Key · GitHub", "Add new SSH Key",
                       "SSH keys let you connect to GitHub without supplying your username and password.", [
        ("text", "ssh_key[title]", "Title", "", ""),
        ("select", "ssh_key[key_type]", "Key type", "", ["Authentication Key", "Signing Key"]),
        ("area", "ssh_key[key]", "Key",
         "Begins with 'ssh-rsa', 'ecdsa-sha2-nistp256', 'ecdsa-sha2-nistp384', 'ecdsa-sha2-nistp521', 'ssh-ed25519', 'sk-ecdsa-sha2-nistp256@openssh.com', or 'sk-ssh-ed25519@openssh.com'"),
    ]),
    "github/emails": ("https://github.com/settings/emails", "Emails · GitHub", "Emails", "Manage your email addresses.", [
        ("text", "user_email[email]", "Add email address", "", ""),
        ("select", "primary_email", "Primary email address", "", ["octocat@example.com"]),
        ("select", "backup_email", "Backup email address", "", ["Allow all verified emails", "Only allow primary email"]),
        ("check", "keep_private", "Keep my email addresses private", ""),
        ("check", "block_push", "Block command line pushes that expose my email", ""),
    ]),
    "gitlab/new_token": ("https://gitlab.com/-/user_settings/personal_access_tokens", "Personal access tokens · GitLab",
                         "Add new token", "Enter the name of your application, and we'll return a unique personal access token.", [
        ("text", "personal_access_token[name]", "Token name", "", ""),
        ("area", "personal_access_token[description]", "Token description", ""),
        ("text", "personal_access_token[expires_at]", "Expiration date", "", "YYYY-MM-DD"),
        ("h", "Select scopes"),
        ("check", "scope_api", "api", "Grants complete read/write access to the API."),
        ("check", "scope_read_api", "read_api", "Grants read access to the API."),
        ("check", "scope_read_repository", "read_repository", "Grants read-only access to repositories."),
        ("check", "scope_write_repository", "write_repository", "Grants read-write access to repositories."),
        ("check", "scope_read_registry", "read_registry", "Grants read-only access to container registry images."),
    ]),
    "gitlab/new_group": ("https://gitlab.com/groups/new#create-group-pane", "New group · GitLab", "Create group",
                         "Groups allow you to manage and collaborate across multiple projects.", [
        ("text", "group[name]", "Group name", "Must start with letter, digit, emoji, or underscore.", "My awesome group"),
        ("text", "group[path]", "Group URL", "", "my-awesome-group"),
        ("radio", "group[visibility_level]", "Visibility level", ["Private", "Internal", "Public"]),
        ("select", "user[role]", "Role", "", ["Software Developer", "Development Team Lead", "DevOps Engineer"]),
        ("select", "group[setup_for_company]", "Who will be using this group?", "", ["My company or team", "Just me"]),
    ]),
    "zenodo/new_community": ("https://zenodo.org/communities/new", "New community | Zenodo", "Setup your new community",
                             "Communities let you curate records and accept submissions.", [
        ("text", "metadata.title", "Community name", "", ""),
        ("text", "slug", "Identifier", "This is your community's unique identifier, used in its web address.", ""),
        ("radio", "access.visibility", "Community visibility", ["Public", "Restricted"]),
        ("h", "Curation policy"),
        ("radio", "access.record_submission_policy", "Records submission policy", ["Open", "Closed"]),
        ("radio", "access.review_policy", "Review policy", ["Review all submissions", "Allow managers, curators and owners to publish without review"]),
        ("area", "metadata.curation_policy", "Curation policy", ""),
    ]),
    "pypi/collaborators": ("https://pypi.org/manage/project/~/collaboration/", "Collaborators · PyPI",
                           "Manage collaborators", "Invite another PyPI user to help maintain this project.", [
        ("text", "username", "Username", "", ""),
        ("select", "role_name", "Role", "", ["Owner", "Maintainer"]),
    ]),
}


def main():
    for key, (source, title, heading, intro, items) in FORMS.items():
        p = HERE / f"{key}.html"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render(source, title, heading, intro, items), encoding="utf-8")
    print(f"{len(FORMS)} fixtures written to {HERE}")


if __name__ == "__main__":
    main()
