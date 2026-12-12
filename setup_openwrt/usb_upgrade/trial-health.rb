#!/usr/bin/ruby
# No Claude/Anthropic requests. Never print proxy authentication or node data.
require 'yaml'
begin
  source = IO.popen(['uci', '-q', 'get', 'openclash.config.config_path'], &:read).strip
  raise 'Invalid active config path' unless source.match?(%r{\A/etc/openclash/config/[A-Za-z0-9_-]+\.yaml\z})
  c = YAML.load_file('/etc/openclash/' + File.basename(source))
  raise 'Core not running' unless system('pidof clash >/dev/null')
  raise 'IPv6 enabled' unless File.read('/proc/sys/net/ipv6/conf/all/disable_ipv6').strip == '1'
  raise 'Extroot missing' unless File.read('/proc/mounts').lines.any? { |l| l.split[1..2] == ['/overlay', 'ext4'] }
  raise 'Provider fallback missing' unless c.dig('x-setup-provider-failover', 'preferred')
  %w[Antigravity-US Antigravity-SG].each do |name|
    g = c.fetch('proxy-groups').find { |x| x['name'] == "setup-failover/service/#{name}" }
    raise 'Service fallback missing' unless g && g['type'] == 'fallback' && g.fetch('proxies').first.start_with?('setup-failover/SHADOWSOCKS/')
  end
  auth = c.fetch('authentication', []).first
  ['https://example.com', 'https://www.baidu.com'].each do |url|
    args = ['curl', '-sS', '--max-time', '20', '-o', '/dev/null', '-w', '%{http_code}', '-x', 'http://127.0.0.1:7890']
    args += ['--proxy-user', auth] if auth
    code = IO.popen(args + [url], &:read)
    raise 'Internet check failed' unless $?.success? && code == '200'
  end
  exit 0
rescue => e
  warn "USB trial check: #{e.message}"
  exit 1
end
