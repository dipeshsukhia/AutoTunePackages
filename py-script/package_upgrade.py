import os
import sys
import subprocess
import shutil
import requests
import json
import re
from git import Repo, GitCommandError, Actor

# Configuration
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
    'package-php-sms'
]

# Ensure the base directory exists
if not os.path.exists(BASE_DIR):
    os.makedirs(BASE_DIR)

def get_github_repos_with_prefix(organization, token, prefix):
    url = f"https://api.github.com/orgs/{organization}/repos"
    headers = {
        "Authorization": f"token {token}"
    }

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

    # Filter repository names based on the prefix
    filtered_repo_names = [repo['name'] for repo in repos if repo['name'].startswith(prefix)]
    return filtered_repo_names

def run_command(command, cwd=None):
    result = subprocess.run(command, shell=True, cwd=cwd, text=True, capture_output=True)
    if result.returncode != 0:
        print(f"Command failed: {command}\nError: {result.stderr}")
        raise Exception(f"Command failed: {command}")
    return result.stdout.strip()

def get_composer_data(repo_path):
    # Get the composer.json content
    composer_file = os.path.join(repo_path, 'composer.json')
    with open(composer_file, 'r') as file:
        composer_data = json.load(file)
    return composer_data

def clone_repo(repo_url, path):
    return Repo.clone_from(repo_url, path)

def is_dev_package(package_name, repo_path):
    try:
        composer_data = get_composer_data(repo_path)        
        # Check if the package exists in require-dev
        return package_name in composer_data.get('require-dev', {})
    except Exception as e:
        print(f"Failed to determine if {package_name} is a dev package: {e}")
        return False
    
def get_major_minor_version(version):
    # Split the version string by '.'
    parts = version.split('.')
    
    # Join the first two parts to get the major.minor version
    major_minor = '.'.join(parts[:2])
    
    return major_minor

def get_php_version():
    try:
        # Run the 'php -v' command to get the PHP version
        result = subprocess.run(['php', '-v'], capture_output=True, text=True, check=True)

        # Extract the PHP version using a regular expression
        version_output = result.stdout
        match = re.search(r'PHP\s+(\d+\.\d+\.\d+)', version_output)
        if match:
            php_version = match.group(1)
            return php_version
        else:
            raise Exception("PHP version not found in output")
    except subprocess.CalledProcessError as e:
        print(f"Command failed: {e}")
        raise

def checkout_or_create_branch(repo, branch_name):
    try:
        repo.git.checkout(branch_name)
    except GitCommandError:
        repo.git.checkout('-b', branch_name)

def replace_packages(repo_path,PR_updates):
    """
    Replaces specific packages with new ones.
    :param repo_path: Path to the repository
    """
    try:        
        composer_data = get_composer_data(repo_path)
        required_packages = composer_data.get('require', {})
        required_dev_packages = composer_data.get('require-dev', {})

        # Replace packages
        for old_package, new_package in PACKAGE_REPLACE.items():
            # Check if the old package is in require or require-dev
            print(f"Replaced {old_package} with {new_package}")
            if old_package in required_packages:
                run_command(f"composer remove {old_package} --no-interaction", cwd=repo_path)
                run_command(f"composer require {new_package}", cwd=repo_path)
                print(f"Replaced {old_package} with {new_package} in require.")
                PR_updates = PR_updates + f"\n\nReplaced {old_package} with {new_package} in require."
            elif old_package in required_dev_packages:
                run_command(f"composer remove --dev {old_package} --no-interaction", cwd=repo_path)
                run_command(f"composer require --dev {new_package}", cwd=repo_path)
                print(f"Replaced {old_package} with {new_package} in require-dev.")
                PR_updates = PR_updates + f"\n\nReplaced {old_package} with {new_package} in require-dev."
            else:
                print(f"{old_package} not found in composer.json. Skipping replacement.")

    except Exception as e:
        print(f"Failed to replace packages: {e}")
    return PR_updates

def update_packages_dependencies(repo_path):    
    composer_data = get_composer_data(repo_path)
    required_packages = composer_data.get('require', {})
    required_dev_packages = composer_data.get('require-dev', {})
    
    for package_name in required_packages.keys():
        if package_name.lower() != "php":
            print(f'Updating {package_name} to the latest version...')
            try:
                run_command(f"composer require {package_name}", cwd=repo_path)
                print(f'{package_name} updated successfully.')
            except Exception as e:
                print(f"Failed to update {package_name}: {e}")
    
    for package_name in required_dev_packages.keys():
        print(f'Updating {package_name} (dev) to the latest version...')
        try:            
            run_command(f"composer require --dev {package_name}", cwd=repo_path)
            print(f'{package_name} (dev) updated successfully.')
        except Exception as e:
            print(f"Failed to update {package_name} (dev): {e}")
    
    # Run composer update to apply the changes
    run_command(['composer', 'update', '-W', '--with-all-dependencies'], cwd=repo_path)
    print('All packages have been updated to their latest minor version versions.')    

def upgrade_php_version_in_composer(repo_path):    
    try:
        php_version = get_major_minor_version(get_php_version())
        composer_file = os.path.join(repo_path, 'composer.json')

        # Load the composer.json file
        with open(composer_file, 'r') as file:
            composer_data = json.load(file)

        # Update the PHP version requirement
        if 'require' in composer_data and 'php' in composer_data['require']:
            composer_data['require']['php'] = f">={php_version}"

        # Save the updated composer.json file
        with open(composer_file, 'w') as file:
            json.dump(composer_data, file, indent=4)        
    except Exception as e:
        print(f"Failed to update packages: {e}")

def update_packages_to_latest_mejor(repo_path,PR_updates):
    try:
        # Run 'composer outdated' command to get the outdated packages
        outdated_output = run_command("composer outdated --direct --format=json", cwd=repo_path)
        # Parse the JSON output
        outdated_packages = json.loads(outdated_output)

        # Check if there are any outdated packages
        if 'installed' in outdated_packages and outdated_packages['installed']:
            print("Outdated packages detected. Updating to the latest versions...")
            # Iterate over each outdated package
            for package_info in outdated_packages['installed']:
                print(package_info)
                latest_version = get_major_minor_version(package_info['latest'])
                old_version = get_major_minor_version(package_info['version'])
                package_name = package_info['name']
                
                # Determine if the package is a dev dependency
                is_dev_dependency = is_dev_package(package_name, repo_path)

                # Update the package to the latest version
                try:
                    if is_dev_dependency:
                        run_command(f"composer require --dev {package_name}:^{latest_version} -W", cwd=repo_path)
                    else:
                        run_command(f"composer require {package_name}:^{latest_version} -W", cwd=repo_path)
                        PR_updates = PR_updates + "\n\n"+package_name+" updated from "+old_version+" to version "+latest_version
                    print(f"{package_name} updated to version {latest_version}")
                except Exception as e:
                    PR_updates = PR_updates + "\n\nFailed to update " + package_name + " from "+old_version+" to version " + latest_version + ":"+ str(e)
                    print(f"Failed to update {package_name} to version {latest_version}: {e}")

        else:
            PR_updates = PR_updates + "\n\nNo outdated packages found."
            print("No outdated packages found.")
        return PR_updates
    
    except Exception as e:
        PR_updates = PR_updates + "\n\nFailed to check and update packages:"+ str(e)
        print(f"Failed to check and update packages: {e}")

    print('All packages have been updated to their latest versions.')

def update_packages_to_latest(repo_path,PR_updates):
    PR_updates = replace_packages(repo_path,PR_updates)
    upgrade_php_version_in_composer(repo_path)
    update_packages_dependencies(repo_path)
    PR_updates = update_packages_to_latest_mejor(repo_path,PR_updates)    
    return PR_updates

def checkout_or_create_branch(repo, branch_name):
    try:
        repo.git.checkout(branch_name)
    except GitCommandError:
        repo.git.checkout('-b', branch_name)

def has_changes(repo):
     # Get the status
    status = repo.git.status()

    # Print the status
    print("Git Status:")
    print(status)
    return bool(repo.git.status('--porcelain'))

def commit_changes(repo, commit_message):
    author = Actor(GITHUB_USERNAME, GITHUB_EMAIL)
    repo.git.add(all=True)
    repo.index.commit(commit_message, author=author)

def push_branch(repo, branch_name):
    origin = repo.remote(name='origin')
    origin.push(branch_name)

def create_pull_request(repo, branch_name, base_branch, title, body):
    organization, repo_name = repo.remotes.origin.url.split('/')[-2:]
    repo_name = repo_name.replace('.git', '')
    url = f"https://api.github.com/repos/{organization}/{repo_name}/pulls"
    headers = {
        'Authorization': f'token {GITHUB_TOKEN}',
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
    return response.json()

def main():
    REPOS = get_github_repos_with_prefix(GITHUB_ORG, GITHUB_TOKEN, PREFIX)    
    for repo_name in REPOS:        
        repo_url = f"https://username:{GITHUB_TOKEN}@github.com/{GITHUB_ORG}/{repo_name}.git"
        repo_path = os.path.join(BASE_DIR, repo_name)
        
        try:
            # Clone the repository
            print(f"Cloning {repo_name}...")
            repo = clone_repo(repo_url, repo_path)
            repo.config_writer().set_value("user", "name", GITHUB_USERNAME).release()
            repo.config_writer().set_value("user", "email", GITHUB_EMAIL).release()
            base_branch = repo.active_branch.name
            run_command("composer install", cwd=repo_path)

            # Check if the branch exists and check it out or create a new one
            branch_name = 'AutoTunePackages_upgrade_packages'
            print(f"Checking out or creating branch {branch_name} for {repo}...")
            checkout_or_create_branch(repo, branch_name)

            # Update packages to the latest versions
            print(f"Updating packages to the latest versions for {repo}...")
            pr_body = f"This PR updates Composer dependencies"
            pr_body = update_packages_to_latest(repo_path,pr_body)
            print(pr_body)            


            if has_changes(repo):
                # Commit changes
                print(f"Committing changes for {repo}...")
                commit_changes(repo, 'chore: auto upgrade Composer dependencies')

                # Push branch
                print(f"Pushing branch {branch_name} for {repo}...")
                push_branch(repo, branch_name)

                # Create pull request
                pr_title = '[AutoTunePackages] Auto Upgrade Composer Dependencies'
                print(f"Creating pull request for {repo}...")
                pr = create_pull_request(repo, branch_name, base_branch, pr_title, pr_body)
                print(f"Pull request created: {pr['html_url']}")

        except Exception as e:
            print(f"Error processing {repo}: {e}")
        
        finally:
            # Clean up the repo directory
            print(f"Cleaning up {repo_path}...")
            if os.path.exists(repo_path):
                shutil.rmtree(repo_path)

if __name__ == "__main__":
    main()
