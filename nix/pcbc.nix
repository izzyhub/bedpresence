# Zener compiler (`pcbc`) from diodeinc/pcb, built from a pinned tag.
#
# Upstream ships a `pcb` launcher that downloads a toolchain per project at
# run time; under Nix we build the toolchain (`pcbc`) itself and expose it as
# `pcb` too, so nothing is downloaded.
{
  lib,
  rustPlatform,
  fetchFromGitHub,
  makeWrapper,
  pkg-config,
  aws-lc,
  zstd,
  sqlite,
  python3,
  kicad,
}:
let
  # pcbc shells out to KiCad's Python (pcbnew) for some layout/import steps.
  kicadPython = python3.withPackages (ps: [ ps.kicad ]);
in
rustPlatform.buildRustPackage (finalAttrs: {
  pname = "pcbc";
  version = "0.4.119";
  src = fetchFromGitHub {
    owner = "diodeinc";
    repo = "pcb";
    tag = "v${finalAttrs.version}";
    hash = "sha256-N6UQMUWyFzWZUzItypcZ4yUSsYCpl57KQUriE9OlCrE=";
  };
  cargoHash = "sha256-PmQjYTcp9RvAS8+wta3Ar+TI+9vdJU3HjX7rWf3sWgw=";
  cargoBuildFlags = [
    "-p"
    "pcbc"
  ];
  doCheck = false;
  # rustls uses aws-lc-rs; nixpkgs' cargo hook links aws-lc-sys to the system lib.
  nativeBuildInputs = [
    makeWrapper
    pkg-config
  ];
  buildInputs = [
    aws-lc
    zstd
    sqlite
  ];

  # The compiler finds its stdlib at <ancestor of exe>/lib/std.
  postInstall = ''
    mkdir -p $out/lib
    cp -R lib/std $out/lib/std
  '';
  postFixup = ''
    wrapProgram $out/bin/pcbc \
      --set-default KICAD_PYTHON_INTERPRETER ${kicadPython}/bin/python3 \
      --set-default KICAD_CLI ${kicad}/bin/kicad-cli \
      --set-default KICAD_PCBNEW ${kicad}/bin/pcbnew
    ln -s pcbc $out/bin/pcb
  '';
  meta = {
    description = "Zener PCB compiler (diodeinc/pcb toolchain)";
    homepage = "https://github.com/diodeinc/pcb";
    license = lib.licenses.mit;
    mainProgram = "pcbc";
  };
})
