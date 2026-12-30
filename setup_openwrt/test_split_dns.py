import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from install_openclash_split_dns import worker, RESTORE, WATCH, HOOK_TEXT

HERE = Path(__file__).resolve().parent

class SplitDNS(unittest.TestCase):
    def config(self):
        return {'proxy-groups':[{'name':'SG','type':'select','proxies':['node']}],
                'proxies':[{'name':'node','type':'ss'}],
                'dns':{'nameserver':['223.5.5.5'],'fallback':['8.8.8.8'],
                       'nameserver-policy':{'+.example.com':'119.29.29.29'},
                       'proxy-server-nameserver-policy':{'+.example.com':'119.29.29.29'},
                       'fake-ip-filter':['+.example.com']},
                'rules':['DOMAIN,foreign.example,DIRECT','DOMAIN,protected.example,SG',
                         'IP-CIDR,17.0.0.0/8,DIRECT','GEOIP,CN,DIRECT','MATCH,DIRECT']}

    def transform(self, c, group='SG', iot_clients=None, protected=True, native=None):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'config.yaml'
            opts=Path(td)/'settings.yaml'
            path.write_text(json.dumps(c)); opts.write_text(json.dumps({'proxy_group':group, 'iot_clients':iot_clients or [], 'dns_protection':protected}))
            raw=Path(td)/'native.yaml'
            if native is not None: raw.write_text(json.dumps(native))
            r=subprocess.run(['ruby',str(HERE/'split_dns.rb'),str(path),str(opts),str(raw)],capture_output=True,text=True)
            # Require output readable without aliases even on older Ruby versions.
            data=subprocess.check_output(['ruby','-ryaml','-rjson','-e',
                'puts JSON.generate(YAML.safe_load(File.read(ARGV[0])))',str(path)],text=True)
            return r.returncode,json.loads(data)

    def test_explicit_foreign_direct_preserved_unknown_proxied(self):
        rc,c=self.transform(self.config())
        self.assertEqual(rc,0)
        self.assertEqual(c['rules'][:2],self.config()['rules'][:2])
        self.assertIn('IP-CIDR,17.0.0.0/8,DIRECT,no-resolve',c['rules'])
        self.assertNotIn('GEOIP,CN,DIRECT',c['rules'])
        self.assertEqual(c['rules'][-2:],['GEOSITE,cn,DIRECT','MATCH,SG'])

    def test_no_inherited_dns_escape_and_idempotence(self):
        rc,c=self.transform(self.config())
        d=c['dns']
        self.assertEqual(d['nameserver'],['https://1.1.1.1/dns-query#SG'])
        self.assertEqual(d['direct-nameserver'],['https://223.5.5.5/dns-query#DIRECT'])
        self.assertEqual(d['proxy-server-nameserver'],d['direct-nameserver'])
        for k in ['fallback','nameserver-policy','proxy-server-nameserver-policy']:
            self.assertNotIn(k,d)
        self.assertEqual(self.transform(c),(0,c))

    def test_direct_fallback_rejected_even_nested(self):
        c=self.config()
        c['proxy-groups'].append({'name':'nested','proxies':['node','DIRECT']})
        c['proxy-groups'][0]['proxies']=['nested']
        rc,result=self.transform(c)
        self.assertNotEqual(rc,0)
        self.assertEqual(result['rules'],['MATCH,REJECT'])

    def test_missing_group_and_cycles_fail_closed(self):
        c=self.config()
        self.assertNotEqual(self.transform(c,'missing')[0],0)
        c['proxy-groups'][0]['proxies']=['SG']
        self.assertNotEqual(self.transform(c)[0],0)

    def test_ip_only_apps_get_domain_routing_without_destination_override(self):
        c=self.config()
        c['sniffer']={'enable':False, 'skip-domain':['Mijia Cloud'],
                      'sniff':{'HTTP':{'ports':[8888],'override-destination':True}}}
        rc,c=self.transform(c)
        self.assertEqual(rc,0)
        s=c['sniffer']
        self.assertTrue(s['enable'])
        self.assertTrue(s['parse-pure-ip'])
        self.assertFalse(s['override-destination'])
        self.assertFalse(s['force-dns-mapping'])
        self.assertEqual(s['skip-domain'],['Mijia Cloud'])
        self.assertIn(8888,s['sniff']['HTTP']['ports'])
        for protocol in ['HTTP','TLS','QUIC']:
            self.assertFalse(s['sniff'][protocol]['override-destination'])
        self.assertEqual(c['rules'][-1],'MATCH,SG')

    def test_iot_scope_order_idempotence_and_removal(self):
        ips=['192.168.5.135','192.168.5.204']
        rc,c=self.transform(self.config(),iot_clients=ips)
        self.assertEqual(rc,0)
        exceptions=c['x-setup-iot-rules']
        self.assertEqual(len(exceptions),2)
        self.assertEqual(exceptions[0],'AND,((SRC-IP-CIDR,192.168.5.135/32),(GEOIP,CN,no-resolve)),DIRECT')
        self.assertEqual(c['rules'][-3:-1],exceptions)
        self.assertEqual(c['rules'][-1],'MATCH,SG')
        self.assertLess(c['rules'].index('DOMAIN,protected.example,SG'),c['rules'].index(exceptions[0]))
        self.assertEqual(self.transform(c,iot_clients=ips),(0,c))
        rc,removed=self.transform(c)
        self.assertTrue(all(r not in removed['rules'] for r in exceptions))
        self.assertEqual(removed['rules'][-1],'MATCH,SG')

    def test_iot_subnet_or_invalid_address_fails_closed(self):
        for ip in ['192.168.5.0/24','999.1.1.1','1.1.1.1),MATCH,DIRECT']:
            rc,c=self.transform(self.config(),iot_clients=[ip])
            self.assertNotEqual(rc,0)
            self.assertEqual(c['rules'],['MATCH,REJECT'])

    def test_off_restores_dns_and_native_unknown_routing_round_trip(self):
        original=self.config()
        rc,on=self.transform(original)
        self.assertEqual(rc,0)
        rc,off=self.transform(on,protected=False)
        self.assertEqual(rc,0)
        self.assertEqual(off['dns'],original['dns'])
        self.assertEqual(off['rules'],original['rules'])
        self.assertNotIn('x-setup-split-dns-original',off)
        self.assertEqual(self.transform(off,protected=False),(0,off))
        self.assertEqual(self.transform(off),(0,on))

    def test_legacy_runtime_migrates_without_leaving_protected_dns(self):
        native=self.config()
        native['dns'].update({'enable':True,'enhanced-mode':'fake-ip','ipv6':False})
        rc,old=self.transform(native)
        del old['x-setup-split-dns-original']
        old['dns']['listen']='0.0.0.0:7874'
        rc,off=self.transform(old,protected=False,native=native)
        self.assertEqual(rc,0)
        self.assertEqual(off['rules'],native['rules'])
        self.assertEqual(off['dns'],dict(native['dns'],listen='0.0.0.0:7874'))

    def test_off_keeps_iot_explicit_rules_and_allows_native_direct_default(self):
        native=self.config()
        native['proxy-groups'][0]['proxies'].append('DIRECT')
        rc,off=self.transform(native,protected=False,iot_clients=['192.168.5.135'])
        self.assertEqual(rc,0)
        self.assertEqual(off['rules'][-1],'MATCH,DIRECT')
        self.assertEqual(off['rules'][-2],off['x-setup-iot-rules'][0])
        self.assertIn('GEOIP,CN,DIRECT',off['rules'])
        self.assertEqual(off['dns'],native['dns'])

    def test_off_restores_cn_rule_changed_by_legacy_hook(self):
        native=self.config()
        native['rules']=[r for r in native['rules'] if r!='GEOIP,CN,DIRECT']
        rc,off=self.transform(self.config(),protected=False,native=native)
        self.assertEqual(rc,0)
        self.assertEqual(off['rules'],native['rules'])

    def test_workers_shell_syntax(self):
        for script in [worker(),worker(True),RESTORE,WATCH,HOOK_TEXT]:
            subprocess.run(['sh','-n'],input=script,text=True,check=True)

if __name__=='__main__': unittest.main()
