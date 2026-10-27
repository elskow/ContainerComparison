{
  description = "Docker vs Podman benchmark environment (native Linux; NixOS VM config; Python env via uv)";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.05";

  outputs = { self, nixpkgs }:
    let
      # Any Linux host arch the nixpkgs revision supports; x86_64 and aarch64 both work.
      systems = [ "x86_64-linux" "aarch64-linux" ];
    in
    {
      # Measurement toolshell; engines stay NixOS-module-managed on the host.
      # Python environment (pandas/scipy/matplotlib/psutil) is uv-managed:
      # `uv sync` from the uv.lock in the repo root.
      devShells = builtins.listToAttrs (map
        (system: {
          name = system;
          value = let pkgs = nixpkgs.legacyPackages.${system}; in pkgs.mkShell {
            packages = with pkgs; [
              uv
              hyperfine
              sysstat          # pidstat
              fio
              iperf3
              stress-ng
              util-linux       # taskset, lsblk
            ];
          };
        })
        systems);

      # Declarative benchmark VM:
      #   nix build .#nixosConfigurations.bench.config.system.build.vm
      # or qcow2 via nixos-rebuild build-image --flake .#bench
      nixosConfigurations = builtins.listToAttrs (map
        (system: {
          name = "bench";
          value = nixpkgs.lib.nixosSystem {
            inherit system;
            modules = [ ./machine/configuration.nix ];
          };
        })
        systems);
    };
}
