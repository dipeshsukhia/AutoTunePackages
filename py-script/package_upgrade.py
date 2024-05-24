import os
import sys
import subprocess
import shutil
import requests
import json
import re
from git import Repo, GitCommandError, Actor

class PackageUpgrade:
    def __init__(self, github_token, github_org, github_username, github_email, base_dir, prefix, package_replace, repos):
        self.github_token = github_token
        self.github_org = github_org
        self.github_username = github_username
        self.github_email = github_email
        self.base_dir = base_dir
        self.prefix = prefix
        self.package_replace = package_replace
        # Check if repos is an empty array or None, then fetch from GitHub
        if not repos:
            self.repos = self.get_github_repos_with_prefix()
        else:
            self.repos = repos

        if not os.path.exists(base_dir):
            os.makedirs(base_dir)

    def get_github_repos_with_prefix(self):
        try:
            url = f"https://api.github.com/orgs/{self.github_org}/repos"
            headers = {"Authorization": f"token {self.github_token}"}
            repos = []
            page = 1

            while True:
                response = requests.get(url, headers=headers, params={"page": page, "per_page": 100})
                if response.status_code != 200:
                    raise Exception(f"Failed to fetch repositories: {response.status_code} {response.text}")

                page_data = response.json()
                if not page_data:
                    break

                repos.extend(page_data)
                page += 1

            filtered_repo_names = [repo['name'] for repo in repos if repo['name'].startswith(self.prefix)]
            return filtered_repo_names
        except Exception as e:
            print(f"Failed to replace packages: {e}")
        return []

    @staticmethod
    def run_command(command, cwd=None):
        result = subprocess.run(command, shell=True, cwd=cwd, text=True, capture_output=True)
        if result.returncode != 0:
            print(f"Command failed: {command}\nError: {result.stderr}")
            raise Exception(f"Command failed: {command}")
        return result.stdout.strip()

    @staticmethod
    def get_composer_data(repo_path):
        composer_file = os.path.join(repo_path, 'composer.json')
        with open(composer_file, 'r') as file:
            composer_data = json.load(file)
        return composer_data

    def setup_repo(self, repo_name, path):
        print(f"Cloning {repo_name}...")
        repo_url = f"https://username:{self.github_token}@github.com/{self.github_org}/{repo_name}.git"
        repo = Repo.clone_from(repo_url, path)
        repo.config_writer().set_value("user", "name", self.github_username).release()
        repo.config_writer().set_value("user", "email", self.github_email).release()
        return repo

    @staticmethod
    def get_major_minor_version(version):
        parts = version.split('.')
        return '.'.join(parts[:2])

    @staticmethod
    def get_php_version():
        try:
            result = subprocess.run(['php', '-v'], capture_output=True, text=True, check=True)
            version_output = result.stdout
            match = re.search(r'PHP\s+(\d+\.\d+\.\d+)', version_output)
            if match:
                return match.group(1)
            else:
                raise Exception("PHP version not found in output")
        except subprocess.CalledProcessError as e:
            print(f"Command failed: {e}")
            raise

    def checkout_or_create_branch(self, repo, branch_name):
        print(f"Checking out or creating branch {branch_name} for {repo}...")
        try:
            repo.git.checkout(branch_name)
        except GitCommandError:
            repo.git.checkout('-b', branch_name)

    def replace_packages(self, repo_path, pr_updates):
        try:
            composer_data = self.get_composer_data(repo_path)
            required_packages = composer_data.get('require', {})
            required_dev_packages = composer_data.get('require-dev', {})

            for old_package, new_package in self.package_replace.items():
                if old_package in required_packages:
                    self.run_command(f"composer remove {old_package} --no-interaction", cwd=repo_path)
                    self.run_command(f"composer require {new_package}", cwd=repo_path)
                    print(f"Replaced {old_package} with {new_package} in require.")
                    pr_updates += f"\n\nReplaced {old_package} with {new_package} in require."
                elif old_package in required_dev_packages:
                    self.run_command(f"composer remove --dev {old_package} --no-interaction", cwd=repo_path)
                    self.run_command(f"composer require --dev {new_package}", cwd=repo_path)
                    print(f"Replaced {old_package} with {new_package} in require-dev.")
                    pr_updates += f"\n\nReplaced {old_package} with {new_package} in require-dev."
                else:
                    print(f"{old_package} not found in composer.json. Skipping replacement.")
        except Exception as e:
            print(f"Failed to replace packages: {e}")
        return pr_updates

    def update_packages_dependencies(self, repo_path):
        try:
            composer_data = self.get_composer_data(repo_path)
            required_packages = composer_data.get('require', {})
            required_dev_packages = composer_data.get('require-dev', {})

            for package_name in required_packages.keys():
                if package_name.lower() != "php":
                    print(f'Updating {package_name} to the latest version...')
                    try:
                        self.run_command(f"composer require {package_name}", cwd=repo_path)
                    except Exception as e:
                        print(f"Failed to update {package_name}: {e}")

            for package_name in required_dev_packages.keys():
                print(f'Updating {package_name} (dev) to the latest version...')
                try:
                    self.run_command(f"composer require --dev {package_name}", cwd=repo_path)
                except Exception as e:
                    print(f"Failed to update {package_name} (dev): {e}")

            self.run_command(['composer', 'update', '-W', '--with-all-dependencies'], cwd=repo_path)
            print('All packages have been updated to their latest minor version versions.')
        except Exception as e:
            print(f"Failed: {e}")

    def upgrade_php_version_in_composer(self, repo_path, pr_updates):
        try:
            composer_data = self.get_composer_data(repo_path)
            php_version = self.get_major_minor_version(self.get_php_version())
            composer_file = os.path.join(repo_path, 'composer.json')

            if 'require' in composer_data and 'php' in composer_data['require']:
                if composer_data['require']['php'] != f">={php_version}":
                    composer_data['require']['php'] = f">={php_version}"
                    pr_updates += "\n\nPHP version update to >=" + php_version
                    with open(composer_file, 'w') as file:
                        json.dump(composer_data, file, indent=4)
        except Exception as e:
            print(f"Failed to update packages: {e}")
        return pr_updates

    def update_packages_to_latest_major(self, repo_path, pr_updates):
        try:
            composer_data = self.get_composer_data(repo_path)
            outdated_output = self.run_command("composer outdated --direct --format=json", cwd=repo_path)
            outdated_packages = json.loads(outdated_output)
            required_dev_packages = composer_data.get('require-dev', {})

            if 'installed' in outdated_packages and outdated_packages['installed']:
                print("Outdated packages detected. Updating to the latest versions...")
                for package_info in outdated_packages['installed']:
                    latest_version = self.get_major_minor_version(package_info['latest'])
                    old_version = self.get_major_minor_version(package_info['version'])
                    package_name = package_info['name']

                    try:
                        if package_name in required_dev_packages:
                            self.run_command(f"composer require --dev {package_name}:^{latest_version} -W", cwd=repo_path)
                            pr_updates += f"\n\n{package_name} updated from {old_version} to version {latest_version}"
                        else:
                            self.run_command(f"composer require {package_name}:^{latest_version} -W", cwd=repo_path)
                            pr_updates += f"\n\n{package_name} updated from {old_version} to version {latest_version}"
                        print(f"{package_name} updated to version {latest_version}")
                    except Exception as e:
                        pr_updates += f"\n\nFailed to update {package_name} from {old_version} to version {latest_version}: {str(e)}"
                        print(f"Failed to update {package_name} to version {latest_version}: {e}")
            else:
                pr_updates += "\n\nNo outdated packages found."
                print("No outdated packages found.")
            return pr_updates
        except Exception as e:
            pr_updates += f"\n\nFailed to check and update packages: {str(e)}"
            print(f"Failed to check and update packages: {e}")
        print('All packages have been updated to their latest versions.')

    def update_packages_to_latest(self, repo_path):
        print(f"Updating packages to the latest versions for {repo_path}...")
        self.run_command("composer install", cwd=repo_path)
        pr_updates = "This PR updates Composer dependencies"
        pr_updates = self.upgrade_php_version_in_composer(repo_path, pr_updates)
        self.update_packages_dependencies(repo_path)
        pr_updates = self.replace_packages(repo_path, pr_updates)
        pr_updates = self.update_packages_to_latest_major(repo_path, pr_updates)
        return pr_updates

    @staticmethod
    def has_changes(repo):
        return bool(repo.git.status('--porcelain'))

    def commit_changes(self, repo):
        print(f"Committing changes for {repo}...")
        commit_message = 'auto upgrade Composer dependencies'
        author = Actor(self.github_username, self.github_email)
        repo.git.add(all=True)
        repo.index.commit(commit_message, author=author)

    @staticmethod
    def push_branch(repo, branch_name):
        print(f"Pushing branch {branch_name} for {repo}...")
        origin = repo.remote(name='origin')
        origin.push(branch_name)

    def create_pull_request(self, repo, branch_name, base_branch, body):
        try:
            print(f"Creating pull request for {repo}...")
            title = '[AutoTunePackages] Auto Upgrade Composer Dependencies'
            organization, repo_name = repo.remotes.origin.url.split('/')[-2:]
            repo_name = repo_name.replace('.git', '')
            url = f"https://api.github.com/repos/{organization}/{repo_name}/pulls"
            headers = {
                'Authorization': f'token {self.github_token}',
                'Accept': 'application/vnd.github.v3+json'
            }
            data = {
                'title': title,
                'body': body,
                'head': branch_name,
                'base': base_branch
            }
            response = requests.post(url, json=data, headers=headers)
            if response.status_code != 201:
                print(f"Error creating pull request for {repo_name}: {response.text}")
            response.raise_for_status()
            pr = response.json()
            print(f"Pull request created: {pr['html_url']}")
        except Exception as e:
            print(f"{e}")

    def process_repos(self):        
        for repo_name in self.repos:
            repo_path = os.path.join(self.base_dir, repo_name)
            try:
                repo = self.setup_repo(repo_name, repo_path)
                base_branch = repo.active_branch.name
                branch_name = 'AutoTunePackages_upgrade_packages'
                self.checkout_or_create_branch(repo, branch_name)
                pr_body = self.update_packages_to_latest(repo_path)

                if self.has_changes(repo):
                    self.commit_changes(repo)
                    self.push_branch(repo, branch_name)
                    self.create_pull_request(repo, branch_name, base_branch, pr_body)
            except Exception as e:
                print(f"Error processing {repo}: {e}")
            finally:
                print(f"Cleaning up {repo_path}...")
                if os.path.exists(repo_path):
                    shutil.rmtree(repo_path)

if __name__ == "__main__":
    GITHUB_TOKEN = sys.argv[1]
    GITHUB_ORG = "entrata"
    GITHUB_USERNAME = 'entrata action'
    GITHUB_EMAIL = 'actions@entrata.com'
    BASE_DIR = './PackageUpgrade'
    PREFIX = "package-php-"
    PACKAGE_REPLACE = {
        "psi/unit-test": "phpunit/phpunit"
    }
    REPOS = [
        #'package-php-queue'
    ]

    package_upgrade = PackageUpgrade(
        GITHUB_TOKEN,
        GITHUB_ORG,
        GITHUB_USERNAME,
        GITHUB_EMAIL,
        BASE_DIR,
        PREFIX,
        PACKAGE_REPLACE,
        REPOS
    )

    package_upgrade.process_repos()
