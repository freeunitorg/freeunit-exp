<?php
namespace Drupal\leaktest\Form;
use Drupal\Core\Ajax\AjaxResponse;
use Drupal\Core\Ajax\HtmlCommand;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
class LeakForm extends FormBase {
  public function getFormId() { return 'leaktest_form'; }
  public function buildForm(array $form, FormStateInterface $form_state, $kind = '') {
    $form['name'] = ['#type' => 'textfield', '#title' => $this->t('Name'), '#required' => TRUE];
    $form['pick'] = ['#type' => 'select', '#title' => 'Pick', '#options' => ['a' => 'A', 'b' => 'B'], '#ajax' => ['callback' => '::ajax', 'wrapper' => 'out']];
    $form['file'] = ['#type' => 'file', '#title' => 'File'];
    $form['out'] = ['#type' => 'container', '#attributes' => ['id' => 'out'], 'x' => ['#markup' => 'picked ' . $form_state->getValue('pick')]];
    $form['go'] = ['#type' => 'submit', '#value' => 'Go'];
    return $form;
  }
  public function ajax(array &$form) { return $form['out']; }
  public function validateForm(array &$form, FormStateInterface $form_state) {
    if ($form_state->getValue('name') === 'bad') { $form_state->setErrorByName('name', 'Bad name'); }
  }
  public function submitForm(array &$form, FormStateInterface $form_state) {
    $f = file_save_upload('file', ['FileExtension' => ['extensions' => 'txt']], 'public://', 0);
    $this->messenger()->addStatus('Saved ' . $form_state->getValue('name') . ($f ? ' with file ' . file_get_contents($f->getFileUri()) : ''));
  }
}
