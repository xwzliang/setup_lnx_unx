# Restore credentials locally on the router; never export hashes/private keys.
require 'yaml'
File.umask(0077)
sig = YAML.load_file('/etc/usb-trial.yaml').fetch('rollback_disk_signature')
disks = Dir.glob('/sys/class/block/sd?').filter_map do |p|
  d = '/dev/' + File.basename(p)
  d if File.open(d, 'rb') { |f| f.seek(440); '%08x' % f.read(4).unpack1('V') } == sig
end
abort 'Recovery disk missing or ambiguous' unless disks.size == 1
dev = disks.first + '2'
offset = File.open(dev, 'rb') do |f|
  h = f.read(96)
  abort 'Recovery root is not squashfs' unless h[0,4] == 'hsqs'
  off = (h[40,8].unpack1('Q<') + 65535) / 65536 * 65536
  f.seek(off + 1024)
  abort 'Expected F2FS overlay not found' unless f.read(4).unpack1('V') == 0xf2f52010
  off
end
loopdev = IO.popen(['losetup', '--find', '--show', '--read-only', '--offset', offset.to_s, dev], &:read).strip
abort 'Read-only loop setup failed' unless $?.success? && loopdev.match?(%r{\A/dev/loop[0-9]+\z})
mount = "/tmp/usb-access-recovery-#{Process.pid}"
Dir.mkdir(mount, 0700)
mounted = false
begin
  mounted = system('mount', '-t', 'f2fs', '-o', 'ro,disable_roll_forward', loopdev, mount)
  abort 'Read-only recovery mount failed' unless mounted
  source = mount + '/upper/etc'
  old = File.read(source + '/shadow').lines.find { |l| l.start_with?('root:') }
  hash = old&.split(':')&.[](1)
  abort 'Original root password is empty or locked' unless hash && hash.start_with?('$') && hash.size > 20
  keys = Dir.glob(source + '/dropbear/dropbear_*_host_key').select { |p| File.lstat(p).file? }
  abort 'Original SSH host keys not found' if keys.empty?
  keydata = keys.to_h { |p| [File.basename(p), File.binread(p)] }
  abort 'Invalid SSH host key file' unless keydata.values.all? { |v| v.size >= 64 }
  current = File.read('/etc/shadow')
  abort 'Current root record is ambiguous' unless current.lines.count { |l| l.start_with?('root:') } == 1
  backup = "/root/usb-initial-access-backup-#{Time.now.to_i}"
  Dir.mkdir(backup, 0700)
  File.write(backup + '/shadow', current)
  Dir.glob('/etc/dropbear/dropbear_*_host_key').each { |p| File.binwrite(backup + '/' + File.basename(p), File.binread(p)) }
  changed = current.lines.map do |line|
    if line.start_with?('root:')
      parts = line.chomp.split(':', -1); parts[1] = hash; parts.join(':') + "\n"
    else
      line
    end
  end.join
  File.open('/etc/shadow.usb-restore', File::WRONLY | File::CREAT | File::EXCL, 0600) { |f| f.write(changed); f.flush; f.fsync }
  File.rename('/etc/shadow.usb-restore', '/etc/shadow')
  previous_keys = Dir.glob('/etc/dropbear/dropbear_*_host_key')
  keydata.each do |name, data|
    path = '/etc/dropbear/' + name
    File.open(path + '.usb-restore', File::WRONLY | File::CREAT | File::EXCL, 0600) { |f| f.write(data); f.flush; f.fsync }
    File.rename(path + '.usb-restore', path)
  end
  previous_keys.reject { |p| keydata.key?(File.basename(p)) }.each { |p| File.unlink(p) }
  abort 'Password verification failed' unless File.read('/etc/shadow').lines.find { |l| l.start_with?('root:') }.split(':')[1] == hash
  puts "Previous password and #{keydata.size} SSH host keys restored on-device; initial credentials backed up at #{backup}"
ensure
  system('sync')
  system('umount', mount) if mounted
  system('losetup', '-d', loopdev)
  Dir.rmdir(mount)
end
