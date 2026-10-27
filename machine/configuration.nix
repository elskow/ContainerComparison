{ config, pkgs, lib, ... }:

{
  boot.kernelPackages = pkgs.linuxPackages;
  virtualisation.docker.enable = true;
  virtualisation.podman = {
    enable = true;
    dockerSocket.enable = false;
    defaultNetwork.settings.dns_enabled = true;
  };

  powerManagement.cpuFreqGovernor = lib.mkDefault "performance";
  services.unattended-upgrade.enable = lib.mkDefault false;
  documentation.enable = lib.mkDefault false;

  services.cron.enable = lib.mkDefault false;
  systemd.timers = lib.mkForce {};

  environment.systemPackages = with pkgs; [
    hyperfine sysstat fio iperf3 stress-ng git
    (python3.withPackages (ps: with ps; [ pandas scipy matplotlib psutil ]))
  ];

  users.users.bench = {
    isNormalUser = true;
    extraGroups = [ "wheel" ];
    initialPassword = "bench";
  };

  system.stateVersion = "25.05";
}
