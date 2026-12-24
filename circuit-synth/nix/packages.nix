# circuit-synth and kicad-sch-api aren't in nixpkgs; both are pure Python,
# so they build from their PyPI sdists. Only the deps the schematic path
# actually imports are kept: upstream also lists an LLM client, a web server,
# twine, SPICE, plotting, etc. as hard runtime deps, and kicad-sch-api pulls
# in an MCP server, none of which `bedpresence.py` touches.
{
  lib,
  python3Packages,
  fetchPypi,
}:
let
  py = python3Packages;

  kicad-sch-api = py.buildPythonPackage rec {
    pname = "kicad-sch-api";
    version = "0.5.6";
    pyproject = true;
    src = fetchPypi {
      pname = "kicad_sch_api";
      inherit version;
      hash = "sha256-8AH6/98XRdelLpBja+K8SuNGOQlJH/+fnUD+H3hC024=";
    };
    build-system = [
      py.setuptools
      py.wheel
    ];
    dependencies = [
      py.sexpdata
      py.pydantic
      py.jinja2
    ];
    pythonRemoveDeps = [
      "mcp"
      "fastmcp"
    ];
    doCheck = false; # tests need KiCad's symbol libraries
    pythonImportsCheck = [ "kicad_sch_api" ];
    meta = {
      description = "Read/write KiCad schematic files (circuit-synth's backend)";
      homepage = "https://github.com/circuit-synth/kicad-sch-api";
      license = lib.licenses.mit;
    };
  };

  circuit-synth = py.buildPythonPackage rec {
    pname = "circuit-synth";
    version = "0.12.1";
    pyproject = true;
    src = fetchPypi {
      pname = "circuit_synth";
      inherit version;
      hash = "sha256-qYWy2RGjcOzKRloTcCM4WMEtMsf7FryNQBs+JUTK+OM=";
    };
    patches = [
      # Resolve schematic pins by number, not name (upstream #619 / PR #611,
      # both still open). Without it KiCad 10's Device:R/C, whose pins are
      # both named "", get every label on pin 1.
      ./circuit-synth-pin-number.patch
    ];
    build-system = [
      py.setuptools
      py.wheel
    ];
    dependencies = [
      kicad-sch-api
      py.loguru
      py.psutil
      py.pyyaml
      py.sexpdata
      py.packaging
      py.networkx
      py.numpy
      py.pydantic
      py.click
      py.rich
      py.cachetools
      py.requests
      py.reportlab # silences a warning printed on every import
    ];
    pythonRemoveDeps = [
      "scipy"
      "matplotlib"
      "aiohttp"
      "aiofiles"
      "fastapi"
      "uvicorn"
      "beautifulsoup4"
      "lxml"
      "pyspice"
      "twine"
      "openai"
      "python-dotenv"
    ];
    doCheck = false; # the suite needs KiCad libraries and network
    pythonImportsCheck = [ "circuit_synth" ];
    meta = {
      description = "Python to KiCad schematic generator";
      homepage = "https://github.com/circuit-synth/circuit-synth";
      license = lib.licenses.mit;
    };
  };
in
{
  inherit kicad-sch-api circuit-synth;
}
