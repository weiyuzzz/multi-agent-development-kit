# Diagnose a Worker terminal

Run in the trusted shell used for Git, preferably inside the intended checkout.
Each example is one line for Windows PowerShell, macOS and Linux.

~~~sh
madk doctor
madk doctor --repository owner/business
madk doctor --repository owner/business --project-repository owner/project --device worker-a
~~~

The first command runs offline. It checks Python, Git, gh, optional dependencies,
Git author and committer configuration and proxy sources. No proxy URLs, email
addresses, secrets or raw command logs are printed. A loopback proxy can work
when its local service is running. Its presence alone is not an error.

The second checks whether Git can list branches over HTTPS and whether gh can
reach the user API independently. A repository with no branches fails the Git
probe. The third also reads the local credential and verifies the private
registry. These checks cannot prove push permission or future availability.
Network probes may use configured credential helpers. The command makes no
repository writes and never changes your Git or proxy settings.

Exit code 2 means a required check failed. Address warnings before committing.
If only Git fails, check Git's HTTPS proxy and credential helper. If only gh
fails, run gh auth status in the same terminal. For an identity failure, check
the selected user, membership and credential store before retrying.
