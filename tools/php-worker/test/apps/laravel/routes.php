
// Routes for test/server.py of tools/php-worker.
Route::match(['get', 'post'], '/state', function (Illuminate\Http\Request $request) {
    $session = $request->session();
    if ($user = $request->query('user')) {
        $session->put('user', $user);
        date_default_timezone_set('Asia/Tokyo');
        ini_set('precision', '5');
        setlocale(LC_ALL, 'C.UTF-8');
        config(['app.name' => $user]);
        app()->setLocale('de');
    }
    $session->put('visits', $session->get('visits', 0) + 1);

    return [
        'user' => $session->get('user'),
        'visits' => $session->get('visits'),
        'zone' => date_default_timezone_get(),
        'pi' => (string) M_PI,
        'locale' => setlocale(LC_ALL, 0),
        'cookie' => [ini_get('session.name'), ini_get('session.cookie_path')],
        'app' => [config('app.name'), app()->getLocale()],
        'post' => $request->post(),
    ];
})->name('state')->withoutMiddleware(
    Illuminate\Foundation\Http\Middleware\PreventRequestForgery::class
);
// Must not reach the next request.
Route::get('/rename', function () {
    session_name('OTHER');
    session_set_cookie_params(['path' => '/shop']);

    return 'renamed';
});
Route::get('/page', fn () => Illuminate\Support\Facades\Blade::render(
    '<a href="{{ route("state") }}">{{ $name }}</a> {{ csrf_token() }}',
    ['name' => request('name', 'nobody')]
));
Route::get('/go', fn () => redirect()->route('state')->with('notice', 'moved'));
Route::get('/boom', fn () => throw new RuntimeException('boom'));
