<?php

namespace App\Controllers;

class Probe extends BaseController
{
    public function state()
    {
        $session = session();
        if ($user = $this->request->getGet('user')) {
            $session->set('user', $user);
            date_default_timezone_set('Asia/Tokyo');
            ini_set('precision', '5');
            setlocale(LC_ALL, 'C.UTF-8');
        }
        $session->set('visits', ($session->get('visits') ?? 0) + 1);

        return $this->response->setJSON([
            'user'   => $session->get('user'),
            'visits' => $session->get('visits'),
            'zone'   => date_default_timezone_get(),
            'pi'     => (string) M_PI,
            'locale' => setlocale(LC_ALL, 0),
            'cookie' => [ini_get('session.name'), ini_get('session.cookie_path')],
            'post'   => $this->request->getPost(),
        ]);
    }

    /** Must not reach the next request. */
    public function rename(): string
    {
        session_name('OTHER');
        session_set_cookie_params(['path' => '/shop']);

        return 'renamed';
    }

    public function page(): string
    {
        return view('page', ['name' => $this->request->getGet('name') ?? 'nobody']);
    }

    public function go()
    {
        return redirect()->to('/page')->with('notice', 'moved');
    }

    public function boom(): never
    {
        throw new \RuntimeException('boom');
    }
}
