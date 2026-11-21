# Saudi Weather Monitor — Local Environment Setup (F02)

**Implementation lead:** Amal Mustafa  
**Reviewer:** Wasan Majed  
**Primary computer:** Amal Mustafa’s Windows computer

## Environment verified

| Component | Observed configuration |
| --- | --- |
| Windows | Windows 11 Home, build 26200 |
| Installed memory | 32.0 GB, with 15.0 GB available during the initial check |
| Windows storage | 693.22 GB free on drive C: during the initial check |
| Linux environment | Ubuntu 26.04.1 LTS running on WSL 2 |
| Git | 2.53.0 inside Ubuntu |
| Docker Engine | Community Edition 29.10.0 on linux/amd64, with both client and server responding |

WSL was installed through Windows PowerShell. Ubuntu was installed from Microsoft Store after the command-line download could not retrieve the distribution list. Amal selected Ubuntu 26.04 LTS during setup. Docker Engine was installed inside Ubuntu from the official Docker package repository.

## Verification results

The commands below record the checks used on the primary computer. The [text evidence record](evidence/environment.txt) contains the observed output and references the supporting screenshots.

| Where the check ran | Command | Observed result |
| --- | --- | --- |
| Windows PowerShell | `wsl --list --verbose` | Ubuntu appeared as `Running` with WSL version `2`. |
| Ubuntu | `git --version` | Git reported version `2.53.0`. |
| Ubuntu | `sudo docker version` | The Docker client connected to the local service. Both the client and server reported version `29.10.0`. |
| Ubuntu | `sudo docker run --rm hello-world` | Docker downloaded the test image and ran the container. The terminal displayed `Hello from Docker!`. |

The container test passed. It verifies that the local Docker installation can run a container. The Saudi Weather Monitor services will be verified separately during project integration.

## Planned project locations and resources

| Item | Planned value |
| --- | --- |
| Project working directory inside Ubuntu | `~/projects/saudi-weather-monitor` |
| Local Docker network | `swm-net` |
| PostgreSQL data volume | `swm-pgdata` |
| Service containers | `swm-db`, `swm-collector`, `swm-dashboard` |

**Review status:** Wasan Majed reviewed and approved the F02 files and evidence.

## References

- [Microsoft Learn — Install WSL](https://learn.microsoft.com/en-us/windows/wsl/install)
- [Docker documentation — Install Docker Engine on Ubuntu](https://docs.docker.com/engine/install/ubuntu/)
