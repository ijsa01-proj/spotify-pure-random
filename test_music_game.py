import unittest
from music_game import *

class TestGame(unittest.TestCase):
    def test_title_aliases(self):
        for a,b in TITLE_ALIASES:
            self.assertIn(base_title(b), title_forms(a))
    def test_collaborations(self):
        self.assertTrue(artist_matches('Sebastián Yatra & Reik', [{'name':'Sebastián Yatra'},{'name':'Reik'}]))
        self.assertFalse(artist_matches('Sebastián Yatra & Reik', [{'name':'Sebastián Yatra'}]))
        self.assertTrue(artist_matches('Bob Marley & The Wailers', [{'name':'Bob Marley & The Wailers'}]))
    def test_resolve_alias_and_diagnostics(self):
        track={'name':'Three Little Birds','uri':'spotify:track:abc','artists':[{'name':'Bob Marley & The Wailers'}]}
        def request(method,endpoint,**kwargs):
            return {'tracks':{'items':[track]}}
        game=MusicGame(request,None,None,None)
        song={'title':'3 Little Birds','artist':'Bob Marley & The Wailers'}
        self.assertEqual(game.resolve(song,set(),True),track)
        self.assertIsNone(game.resolve(song,identities(track),True))
        self.assertIn('duplicate_or_previous',game.last_search_diagnostics[0]['reasons'])
        self.assertIsNone(game.resolve(dict(song,artist='Other Artist'),set(),True))
        self.assertIn('artist_mismatch',game.last_search_diagnostics[0]['reasons'])
    def test_order(self):
        result=build_playlist_order(list(range(50)),list('abcde'))
        self.assertEqual(result[10::11],list('abcde'))
        self.assertEqual([x for x in result if isinstance(x,int)],list(range(50)))
    def test_matching(self):
        self.assertTrue(valid_title('Pan','8NJNqPuaeMNatAP'))
        self.assertFalse(valid_title('ZZZZ','8NJNqPuaeMNatAP'))
        self.assertTrue(contains_word('El corazón','corazon'))
        self.assertFalse(contains_word('Mariposa','mar'))
    def test_parse(self):
        self.assertEqual(parse_songs('1. Song — Artist'),[{'title':'Song','artist':'Artist'}])
    def test_full_generation(self):
        def track(title, ident):
            return {'name':title,'uri':'spotify:track:'+str(ident),'artists':[{'name':'Artist'}]}
        main = [track('Song '+str(i), i) for i in range(50)]
        words = ['pan','manta','pena','name','jam']
        library = [track(w, 100+i) for i,w in enumerate(words[:4])]
        fallback = track('Jam',104)
        writes=[]
        def request(method, endpoint, **kwargs):
            if endpoint.startswith('/me/playlists') and method=='GET':return {'items':[]}
            if method=='POST':return {'id':'playlist','public':False}
            q=kwargs['params']['q']
            return {'tracks':{'items':[t for t in main+[fallback] if ('"'+t['name']+'"') in q or t is fallback and 'jam' in q]}}
        game=MusicGame(request,lambda:{'id':'me'},lambda:library,lambda p,t:writes.extend(t))
        result=game.generate('8NJNqPuaeMNatAP',[{'title':t['name'],'artist':'Artist'} for t in main],words,validate_seed=False)
        self.assertEqual(result['total_tracks'],55)
        self.assertEqual([t for i,t in enumerate(writes,1) if i%11],main)
        self.assertEqual({d['position'] for d in result['word_matches']},{11,22,33,44,55})
        self.assertEqual(sum(d['source']=='spotify_search' for d in result['word_matches']),1)
        self.assertTrue(all(d['search_term']==d['word'] and not d['shortened'] for d in result['word_matches']))
    def test_no_write_on_missing(self):
        def request(method, endpoint, **kwargs):
            self.assertEqual(method,'GET')
            if endpoint.startswith('/me/playlists'):return {'items':[]}
            return {'tracks':{'items':[]}}
        game=MusicGame(request,lambda:{'id':'me'},lambda:[],lambda *a:self.fail('write'))
        result=game.generate('8NJNqPuaeMNatAP',[{'title':'Pan','artist':'X'}]*50,['pan','manta','pena','name','jam'],validate_seed=False)
        self.assertEqual(result['status'],'incomplete')
        self.assertFalse(result['playlist_changed'])
    def test_subtitles(self):
        for title, actual, artist in [('Un millón de amigos','Un Millón de Amigos (Um Milhão de Amigos)','Roberto Carlos'),('Un mundo ideal','Un Mundo Ideal (Tema De Aladdin)','Ricardo Montaner')]:
            t={'name':actual,'uri':'spotify:track:abc','artists':[{'name':artist}]}
            game=MusicGame(lambda *a,**k:{'tracks':{'items':[t]}},None,None,None)
            song={'title':title,'artist':artist}
            self.assertEqual(game.resolve(song,set(),True),t)
            self.assertIsNone(game.resolve(song,set(),True,'manual'))
            self.assertTrue(game.last_candidates[t['uri']][1])
            self.assertIsNone(game.resolve(song,identities(t),True))

    def test_manual_resume(self):
        def track(title,i):return {'name':title,'uri':'spotify:track:'+str(i),'artists':[{'name':'Artist'}]}
        main=[track('Song '+str(i),i) for i in range(50)]
        requested=[{'title':t['name'],'artist':'Artist'} for t in main]
        main[9]['name']+=' (Subtitle)'
        words=['pan','manta','pena','name','jam']; library=[track(w,100+i) for i,w in enumerate(words)]
        searches=[]; writes=[]
        def request(method,endpoint,**kwargs):
            if endpoint.startswith('/me/playlists') and method=='GET':return {'items':[]}
            if method=='POST':return {'id':'playlist','public':False}
            q=kwargs['params']['q'];searches.append(q)
            return {'tracks':{'items':[t for i,t in enumerate(main) if ('"Song '+str(i)+'"') in q]}}
        game=MusicGame(request,lambda:{'id':'me'},lambda:library,lambda p,t:writes.extend(t))
        result=game.generate('8NJNqPuaeMNatAP',requested,words,validate_seed=False,mode='manual')
        self.assertEqual(result['matched_songs'],49);self.assertFalse(writes)
        count=len(searches)
        with self.assertRaises(ValueError):game.confirm(result['session_id'],{'9':'spotify:track:fake'})
        result=game.confirm(result['session_id'],{'9':main[9]['uri']})
        self.assertEqual(result['total_tracks'],55);self.assertEqual(len(searches),count)
        self.assertEqual([t for i,t in enumerate(writes,1) if i%11],main)
    def test_word_partial_title(self):
        track = {'name':'El ayudante','uri':'spotify:track:1','artists':[{'name':'Artist'}]}
        game = MusicGame(lambda *a, **k: self.fail('Unneeded Spotify search'),None,None,None)
        self.assertEqual(game.find_word_track('Ayuda',[track],set(),True),(track,'library','ayuda'))

    def test_word_artist_and_accents(self):
        track = {'name':'Una canción','uri':'spotify:track:2','artists':[{'name':'Ayúdame'}]}
        game = MusicGame(lambda *a, **k: self.fail('Unneeded Spotify search'),None,None,None)
        self.assertEqual(game.find_word_track('Ayuda',[track],set(),True),(track,'library','ayuda'))

    def test_word_shortening_prefers_longest_match(self):
        def track(name, i):
            return {'name':name,'uri':'spotify:track:'+str(i),'artists':[{'name':'XYZ'}]}
        shorter = track('Ay!',1)
        longer = track('Ayudo',2)
        game = MusicGame(lambda *a, **k: self.fail('Unneeded Spotify search'),None,None,None)
        self.assertEqual(word_search_terms('Ayuda'),['ayuda','ayud','ayu','ay','a'])
        self.assertEqual(game.find_word_track('Ayuda',[shorter,longer],set(),True),(longer,'library','ayud'))
        self.assertEqual(game.find_word_track('Ayuda',[shorter],set(),True),(shorter,'library','ay'))
        single = track('Casa',3)
        self.assertEqual(game.find_word_track('Ayuda',[single],set(),True),(single,'library','a'))

    def test_word_fallback_and_filters(self):
        def track(name, i, **kwargs):
            return {'name':name,'uri':'spotify:track:'+str(i),'artists':[{'name':'XYZ'}],**kwargs}
        blocked = track('Ayuda',1)
        explicit = track('El ayudante',2,explicit=True)
        first = track('Ayudo',3)
        second = track('Te ayudo',4)
        queries = []
        def request(method, endpoint, **kwargs):
            q = kwargs['params']['q']
            queries.append(q)
            results = [blocked,explicit,first,second] if q == 'ayud' else [blocked,explicit]
            return {'tracks':{'items':results}}
        game = MusicGame(request,None,None,None)
        self.assertEqual(game.find_word_track('Ayuda',[blocked,explicit],identities(blocked),True),(first,'spotify_search','ayud'))
        self.assertEqual(queries,['ayuda','ayud'])

    def test_word_no_match_even_at_one_letter(self):
        game = MusicGame(lambda *a, **k: {'tracks':{'items':[]}},None,None,None)
        self.assertEqual(game.find_word_track('Ayuda',[],set(),True),(None,None,None))
if __name__=='__main__':unittest.main()
