<?php

namespace App\Controller;

use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\{JsonResponse, Request, Response};
use Symfony\Component\Routing\Attribute\Route;

class ProbeController extends AbstractController {

  #[Route('/state', name: 'state')]
  public function state(Request $request): JsonResponse {
    $session = $request->getSession();
    if ($user = $request->query->get('user')) {
      $session->set('user', $user);
      date_default_timezone_set('Asia/Tokyo');
      ini_set('precision', '5');
      setlocale(LC_ALL, 'C.UTF-8');
      set_error_handler(fn() => TRUE);
    }
    $session->set('visits', $session->get('visits', 0) + 1);
    $handler = set_error_handler(NULL);
    restore_error_handler();
    return $this->json([
      'user' => $session->get('user'),
      'visits' => $session->get('visits'),
      'zone' => date_default_timezone_get(),
      'pi' => (string) M_PI,
      'locale' => setlocale(LC_ALL, 0),
      'sessions' => basename(session_save_path()),
      'cookie' => [ini_get('session.name'), ini_get('session.cookie_path')],
      'post' => $request->request->all(),
      'handler' => get_debug_type(is_array($handler) ? $handler[0] : $handler),
    ]);
  }

  /** Must not reach the next request. */
  #[Route('/rename')]
  public function rename(): Response {
    session_name('OTHER');
    session_set_cookie_params(['path' => '/shop']);
    return new Response('renamed');
  }

  #[Route('/page', name: 'page')]
  public function page(Request $request): Response {
    return $this->render('page.html.twig', ['name' => $request->query->get('name', 'nobody')]);
  }

  #[Route('/go')]
  public function go(): Response {
    $this->addFlash('notice', 'moved');
    return $this->redirectToRoute('page');
  }

  #[Route('/boom')]
  public function boom(): never {
    throw new \RuntimeException('boom');
  }

}
