#!/usr/bin/ruby
# Original disk signature is recorded by the upgrade installer, not sdX naming.
require 'yaml'
settings = YAML.load_file('/etc/usb-trial.yaml')
signature = settings.fetch('rollback_disk_signature')
disks = Dir.glob('/sys/class/block/sd?').filter_map do |p|
  d = '/dev/' + File.basename(p)
  d if File.open(d, 'rb') { |f| f.seek(440); '%08x' % f.read(4).unpack1('V') } == signature
end
abort 'Rollback disk identity is ambiguous/missing' unless disks.size == 1
mount = '/tmp/usb-trial-ssd-boot'
Dir.mkdir(mount) unless Dir.exist?(mount)
abort 'Cannot mount rollback boot partition' unless system('mount', '-t', 'ext4', '-o', 'rw,noatime', disks.first + '1', mount)
begin
  cfg = File.read(mount + '/boot/grub/grub.cfg')
  abort 'Rollback boot configuration mismatch' unless cfg.include?('--id usb-trial') && cfg.include?("root=PARTUUID=#{signature}-02")
  mode = ARGV.fetch(0, 'arm')
  abort 'Expected arm or disarm' unless %w[arm disarm].include?(mode)
  abort 'Unexpected GRUB default' unless cfg.scan(/^set default="(?:0|usb-trial)"$/).size == 1
  target = mode == 'arm' ? 'usb-trial' : '0'
  cfg = cfg.sub(/^set default="(?:0|usb-trial)"$/, "set default=\"#{target}\"")
  path = mount + '/boot/grub/grub.cfg'
  File.open(path + '.new', 'wb', 0644) { |f| f.write(cfg); f.flush; f.fsync }
  File.rename(path + '.new', path)

ensure
  system('sync')
  system('umount', mount)
end
