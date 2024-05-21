import os
import sys
import subprocess
import shutil
import requests
import json
from git import Repo, GitCommandError, Actor

# Configuration
GITHUB_TOKEN = sys.argv[1]
GITHUB_USERNAME = 'github action'
GITHUB_EMAIL = 'actions@github.com'
REPOS = [    
  'entrata/package-php-queue',
  'entrata/package-php-nacha',
  'entrata/package-php-x12'
  # Add more repositories here
]
BASE_DIR = './PackageUpgrade'

# Ensure the base directory exists
if not os.path.exists(BASE_DIR):
    os.makedirs(BASE_DIR)

def run_command(command, cwd=None):
    result = subprocess.run(command, shell=True, cwd=cwd, text=True, capture_output=True)
    if result.returncode != 0:
        print(f"Command failed: {command}\nError: {result.stderr}")
        raise Exception(f"Command failed: {command}")
    return result.stdout.strip()

def clone_repo(repo_url, path):
    return Repo.clone_from(repo_url, path)

def check_outdated_composer_dependencies(repo_path):
    return run_command("composer outdated", cwd=repo_path)

def update_composer_dependencies(repo_path):
    return run_command("composer update -W", cwd=repo_path)

def update_packages_to_latest(repo_path):
    composer_file = os.path.join(repo_path, 'composer.json')
    with open(composer_file, 'r') as file:
        composer_data = json.load(file)

    required_packages = composer_data.get('require', {})
    required_dev_packages = composer_data.get('require-dev', {})

    for package in required_packages.keys():
        print(f'Updating {package} to the latest version...')
        try:
            run_command(['composer', 'remove', package], cwd=repo_path)
            run_command(['composer', 'require', package], cwd=repo_path)
            print(f'{package} updated successfully.')
        except Exception as e:
            print(f"Failed to update {package}: {e}")

    for package in required_dev_packages.keys():
        print(f'Updating {package} (dev) to the latest version...')
        try:
            run_command(['composer', 'remove', package], cwd=repo_path)
            run_command(['composer', 'require', '--dev', package], cwd=repo_path)
            print(f'{package} (dev) updated successfully.')
        except Exception as e:
            print(f"Failed to update {package} (dev): {e}")

    print('All packages have been updated to their latest versions.')

def checkout_or_create_branch(repo, branch_name):
    try:
        repo.git.checkout(branch_name)
    except GitCommandError:
        repo.git.checkout('-b', branch_name)

def has_changes(repo):
    return bool(repo.git.status('--porcelain'))

def commit_changes(repo, commit_message, author):
    if has_changes(repo):
        print("Changes detected. Staging changes...")
        try:
            repo.git.add(all=True)
            print("Changes staged successfully.")
        except Exception as e:
            print(f"Error staging changes: {e}")

        print("Committing changes...")
        try:
            repo.index.commit(commit_message, author=author)
            print("Changes committed successfully.")
        except Exception as e:
            print(f"Error committing changes: {e}")
    else:
        print("No changes to commit.")

def push_branch(repo, branch_name):
    origin = repo.remote(name='origin')
    origin.push(branch_name)

def create_pull_request(repo, branch_name, title, body):
    owner, repo_name = repo.remotes.origin.url.split('/')[-2:]
    repo_name = repo_name.replace('.git', '')
    url = f"https://api.github.com/repos/{owner}/{repo_name}/pulls"
    headers = {
        'Authorization': f'token {GITHUB_TOKEN}',
        'Accept': 'application/vnd.github.v3+json'
    }
    data = {
        'title': title,
        'body': body,
        'head': branch_name,
        'base': 'main'
    }
    response = requests.post(url, json=data, headers=headers)
    if response.status_code != 201:
        print(f"Error creating pull request for {repo_name}: {response.text}")            
    response.raise_for_status()
    return response.json()

def main():
    for repo in REPOS:
        repo_url = f"https://username:{GITHUB_TOKEN}@github.com/{repo}.git"
        repo_path = os.path.join(BASE_DIR, repo.split('/')[-1])
        
        try:
            # Clone the repository
            print(f"Cloning {repo}...")
            repo = clone_repo(repo_url, repo_path)
            repo.config_writer().set_value("user", "name", GITHUB_USERNAME).release()
            repo.config_writer().set_value("user", "email", GITHUB_EMAIL).release()

            # Check if the branch exists and check it out or create a new one
            branch_name = 'upgrade_packages'
            print(f"Checking out or creating branch {branch_name} for {repo}...")
            checkout_or_create_branch(repo, branch_name)

            # Update dependencies after checking out the branch
            print(f"Updating dependencies for {repo}...")
            update_output = update_composer_dependencies(repo_path)
            print(update_output)

            # Update packages to the latest versions
            print(f"Updating packages to the latest versions for {repo}...")
            update_packages_to_latest(repo_path)
            print(update_output)            

            # # Check outdated dependencies
            # print(f"Checking outdated dependencies for {repo}...")
            # outdated = check_outdated_composer_dependencies(repo_path)
            # print(outdated)

            # Create an author signature
            author = Actor(GITHUB_USERNAME, GITHUB_EMAIL)

            #if has_changes(repo):                
            # Commit changes
            print(f"Committing changes for {repo}...")
            commit_changes(repo, 'chore: auto upgrade Composer dependencies', author)

            # Push branch
            print(f"Pushing branch {branch_name} for {repo}...")
            push_branch(repo, branch_name)

            # Create pull request
            pr_title = 'Auto Upgrade Composer Dependencies'
            pr_body = f"This PR updates Composer dependencies:\n\n{outdated}\n\n{update_output}"
            print(f"Creating pull request for {repo}...")
            pr = create_pull_request(repo, branch_name, pr_title, pr_body)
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
