# REshare - Binary Ninja

These scripts allow import/export to/from the [REshare](https://github.com/v-p-b/reshare) exchange format in Binary Ninja.

As these tools are highly opinionated (what data to touch, how, when...) I'm currently aiming for script-like behavior, so the code can be easily tweaked. Thus the configuration interface is currently constrants on the top of the scripts. We may change this to something more advanced, suggestions welcome! 

**Don't forget to install dependencies to your PyGhidra virtual environment:**

```
(venv) pip install .
```

## Usage

### Exporter

The exporter currently handles function symbols and data types (incl. function signatures).

Configuration variables (set as environment variables):

* `EXPORT_PATH` - Path to the export file.
* `LOG_FILE` - The console can't hold too much information so it's good to have an on-disk log to investigate any failed exports.
* `LOG_LEVEL` - Log level (use constant names from Pythons `logging`)

## Development

You should use the install script bundled with Binary Ninja to install the API to your development environment:

``
$ source /path/to/venv/bin/activate
(venv) $ /path/to/binaryninja/scripts/install_api.py --install-on-pyenv
```
